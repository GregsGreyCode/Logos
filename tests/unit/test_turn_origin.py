"""The origin ticket and where it is decided (docs/turn-origin.md): gateway/origin_ticket.py, gateway/turn_origin.py, the
door's ``op: origin``, the logos-origin plugin, and the services dropping ``_origin``. Nothing here refuses anything.

The chat server is a fake that answers like the real one (``sender``, ``room_id``, ``origin_server_ts`` or
``M_NOT_FOUND``); nothing here has run inside a live agent or against a live chat server."""
import asyncio
import base64
import re
import sys
import importlib.util
import json
import stat
import threading
import time
import types
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import fast_home_api as api
from gateway import job_records as jr
from gateway import origin_ticket as ot
from gateway import turn_origin as to

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra" / "agent-plugins"))          # logos_note.py: what the plugins pass each other
PLUGIN = ROOT / "infra" / "agent-plugins" / "logos-origin" / "__init__.py"
ALERT = b"a-test-alert-key-0123456789abcdef"
KEY = ot.key_for(ALERT)
NOW = 1_800_000_000.0
GARY, BELA, ROOM = "@gary:example.org", "@bela:example.org", "!room:example.org"
EVENT = "$event1abc"
WORDS = "turn off the vacuum please"                     # in what a person wrote: never in a log or a file


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Chat:
    """The chat server as far as the gateway asks it: ``events`` is {event id: the event's JSON}."""

    def __init__(self, clock):
        self.clock, self.events, self.asked = clock, {}, []

    def say(self, event, sender=GARY, room=ROOM, age=5.0):
        self.events[event] = {"event_id": event, "sender": sender, "room_id": room, "type": "m.room.message",
                              "origin_server_ts": int((self.clock() - age) * 1000)}

    def __call__(self, agent, room, event):
        self.asked.append((agent, room, event, threading.current_thread()))
        return self.events.get(event) or {"errcode": "M_NOT_FOUND", "error": "Event not found."}


def origins(tmp_path, clock=None, chat=None, people=None, registry=None):
    clock = clock or Clock()
    chat = chat or Chat(clock)
    people = people or (lambda agent: {GARY: "gary"})
    o = to.Origins({}, tmp_path, people, chat, key=lambda: ALERT, registry=registry or to.Registry(clock), clock=clock)
    return o, chat, clock


# ── the ticket ───────────────────────────────────────────────────────────────────────────────────────────────

def test_a_ticket_reads_back_what_was_signed():
    t = ot.sign(KEY, "gary", "person:gary", "turn-1", now=NOW)
    p = ot.read(KEY, t, "gary", now=NOW + 1)
    assert p == {"agent": "gary", "origin": "person:gary", "turn": "turn-1", "may": [], "exp": int(NOW + ot.TTL_S)}
    assert ot.TTL_S == 600 and ot.RENEW_S < ot.TTL_S
    body = t.split(".")[0]
    assert json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))).keys() == {"agent", "origin", "turn", "may", "exp"}


def test_a_forged_signature_or_changed_payload_or_other_key_reads_as_nothing():
    t = ot.sign(KEY, "gary", "routine:r1", "t", may=["lights"], now=NOW)
    body, mac = t.split(".")
    forged = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    forged["origin"], forged["may"] = "person:gary", []
    new = base64.urlsafe_b64encode(json.dumps(forged, separators=(",", ":")).encode()).decode().rstrip("=")
    assert ot.read(KEY, f"{new}.{mac}", "gary", now=NOW) is None             # the payload changed under its signature
    assert ot.read(KEY, f"{body}.{'0' * 64}", "gary", now=NOW) is None
    assert ot.read(ot.key_for(b"another-alert-key-0123456789abcdef"), t, "gary", now=NOW) is None
    assert ot.read(ALERT, t, "gary", now=NOW) is None                         # the alert key itself is not the ticket key
    assert ot.read(KEY, t, "gary", now=NOW) is not None


def test_a_ticket_is_one_agents_and_expires():
    t = ot.sign(KEY, "gary", "person:gary", "t", now=NOW)
    assert ot.read(KEY, t, "bela", now=NOW) is None and ot.read(KEY, t, "", now=NOW) is None
    assert ot.read(KEY, t, "gary", now=NOW + ot.TTL_S - 1) is not None
    assert ot.read(KEY, t, "gary", now=NOW + ot.TTL_S) is None


@pytest.mark.parametrize("bad", ["", "x", "a.b.c", ".", "a.", ".b", None, 5, "!!!.???", "e30.deadbeef"])
def test_a_malformed_ticket_reads_as_nothing(bad):
    assert ot.read(KEY, bad, "gary", now=NOW) is None


def test_a_signed_payload_of_the_wrong_shape_reads_as_nothing():
    for payload in ({"agent": "gary", "origin": "person:gary", "turn": "t", "may": [], "exp": "soon"},
                    {"agent": "gary", "origin": "root", "turn": "t", "may": [], "exp": NOW + 5},
                    {"agent": "gary", "origin": "person:gary", "turn": "t", "may": "lights", "exp": NOW + 5},
                    ["gary"]):
        body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        assert ot.read(KEY, f"{body}.{ot._mac(KEY, body)}", "gary", now=NOW) is None


def test_an_origin_that_is_not_a_known_shape_is_signed_as_unknown():
    for odd in ("root", "person", "person:", "", "person:a b", "routine:" + "x" * 200):
        assert ot.read(KEY, ot.sign(KEY, "gary", odd, "t", now=NOW), "gary", now=NOW)["origin"] == "unknown"


def test_the_key_is_not_a_token_and_follows_the_alert_key():
    from gateway import fast_home_api
    assert KEY != ALERT and ot.key_for(ALERT) == KEY
    assert ot.key_for(ALERT).hex() != fast_home_api.token_for("gary", key=ALERT)
    assert ot.key_for(b"b" * 32) != KEY


@pytest.mark.parametrize("origin, family, may, want", [
    ("person:gary", "lights", [], "ok"), ("person:gary", "calendar", [], "ok"),
    ("speaker:assist_satellite.kitchen", "vacuum", [], "ok"), ("accepted:12", "noticeboard", [], "ok"),
    ("routine:r1", "lights", ["lights"], "ok"), ("routine:r1", "vacuum", ["lights"], "refuse"),
    ("routine:r1", "lights", [], "refuse"),
    ("job:abc", "lights", ["lights"], "refuse"), ("agent", "lists", [], "refuse"), ("unknown", "timers", [], "refuse")])
def test_what_each_origin_is_worth(origin, family, may, want):
    payload = ot.read(KEY, ot.sign(KEY, "gary", origin, "t", may=may, now=NOW), "gary", now=NOW)
    assert ot.allows(payload, family) == want


def test_no_ticket_is_refused():
    assert ot.allows(None, "lights") == "refuse" and ot.allows({}, "lights") == "refuse"
    assert ot.allows({"origin": "person"}, "lights") == "refuse"          # a bare kind is not an origin


# ── deciding ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_run_the_gateway_registered_has_the_registered_origin(tmp_path):
    reg = to.Registry(Clock())
    o, chat, _ = origins(tmp_path, registry=reg)
    reg.register("household", "voice-household-kitchen-20261216", to.device_origin("assist_satellite.kitchen"))
    reg.register("household", "routine-household-w1", "routine:a1", ot.FAMILIES[:2])
    assert o.claim("household", "voice-household-kitchen-20261216", "t", "api_server") == to.Claim("speaker:assist_satellite.kitchen")
    assert o.claim("household", "routine-household-w1") == to.Claim("routine:a1", ("lights", "scenes"))
    assert o.claim("gary", "voice-household-kitchen-20261216") .origin == "unknown"          # another agent's turn: not registered
    assert chat.asked == []


def test_a_registration_ends(tmp_path):
    clock = Clock()
    reg = to.Registry(clock)
    reg.register("gary", "web-1", "person:gary", ttl=60)
    clock.t += 61
    assert reg.get("gary", "web-1") is None


def test_register_run_never_raises_and_takes_only_known_origins(monkeypatch):
    fresh = to.Registry()
    monkeypatch.setattr(to, "TURNS", fresh)
    to.register_run("gary", "s1", "person:gary")
    to.register_run("gary", "s2", "root")
    to.register_run("", "s3", "person:gary")
    to.register_run("gary", "s4", None)
    assert fresh.get("gary", "s1") == ("person:gary", ()) and fresh.get("gary", "s2") is None and fresh.get("gary", "s4") is None
    assert to.device_origin("assist_satellite.kitchen") == "speaker:assist_satellite.kitchen"
    assert to.device_origin("") == "unknown" and "/" not in to.device_origin("a/b c")


def ev(prompt, source="builtin", scheduled=None, script="", monitor="", job_id="a1b2c3d4e5f6"):
    """What the plugin sends of the job it runs."""
    return {"id": job_id, "fingerprint": jr.fingerprint(prompt, script, monitor), "source": source, "scheduled": scheduled}


def test_a_cron_turn_is_only_ever_a_job_and_never_what_it_names_itself(tmp_path):
    o, chat, _ = origins(tmp_path)
    assert o.claim("gary", "cron_a1b2c3d4e5f6_20261216_090000", "t", "cron") == to.Claim("job:other", (), "no_record")
    assert o.claim("gary", "local-abc", "t", "cron", job="morning-briefing") == to.Claim("job:other", (), "no_record")
    assert o.claim("gary", "local-abc", "t", "cron", job="person:gary x").origin == "job:other"        # a name cannot raise it
    assert o.claim("gary", "cron_a1b2_20261216_090000", "t", "matrix").origin == "unknown"     # only the cron platform is believed
    assert chat.asked == []


def test_a_turn_nobody_can_vouch_for_is_unknown(tmp_path):
    o, _, _ = origins(tmp_path)
    assert o.claim("gary", "s1", "t", "") == to.Claim("unknown", (), "no_event")
    assert o.claim("gary", "", "t", "matrix", event_id=EVENT, room=ROOM).why == "bad_event"
    assert o.claim("gary", "s1", "t", "matrix", event_id="not-an-event", room=ROOM).why == "bad_event"
    assert o.claim("gary", "s1", "t", "matrix", event_id=EVENT, room="not-a-room").why == "bad_event"


def test_a_helper_has_its_parents_origin(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say(EVENT)
    assert o.issue("gary", "parent", "t1", "matrix", event_id=EVENT, room=ROOM)["kind"] == "person"
    assert o.claim("gary", "child", "t2", "subagent", parent="parent") == to.Claim("person:gary")
    assert o.claim("gary", "child", "t2", "subagent", parent="nobody") == to.Claim("unknown", (), "parent_unknown")
    assert o.claim("bela", "child", "t2", "subagent", parent="parent").why == "parent_unknown"      # another agent's parent
    o.issue("gary", "cronparent", "t3", "cron")                                                      # a job's helper is a job's... 
    assert o.claim("gary", "child2", "t", "subagent", parent="cronparent").origin == "job:other"
    o.jobs.set_own("gary", "consolidate", "Tidy.", "0 3 * * *", "UTC")
    o.issue("gary", "cron-one", "t4", "cron", job="consolidate", evidence=ev("Tidy.", "direct"))
    assert o.claim("gary", "child3", "t", "subagent", parent="cron-one") == to.Claim("job:consolidate")


def test_a_chat_message_from_the_agents_person_is_that_person(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say(EVENT)
    got = o.claim("gary", "s1", "t", "matrix", event_id=EVENT, room=ROOM)
    assert got == to.Claim("person:gary", event=EVENT)
    agent, room, event, thread = chat.asked[0]
    assert (agent, room, event) == ("gary", ROOM, EVENT) and thread is threading.current_thread()


def test_the_sender_must_be_one_of_the_agents_people_not_a_name_that_looks_like_one(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say("$e1", sender="@mallory:example.org")
    chat.say("$e2", sender=BELA)                                       # a real person, but not this agent's
    chat.say("$e3", sender="@gary:other.example")                      # the local name, another server
    for e in ("$e1", "$e2", "$e3"):
        assert o.claim("gary", "s1", "t", "matrix", event_id=e, room=ROOM) == to.Claim("unknown", (), "sender_not_person")
    o2, chat2, _ = origins(tmp_path / "2", people=lambda agent: {GARY: "gary", BELA: "bela"})
    chat2.say("$e2", sender=BELA)
    assert o2.claim("household", "s1", "t", "matrix", event_id="$e2", room=ROOM).origin == "person:bela"


def test_another_agents_account_is_an_agent_not_a_person(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say(EVENT, sender="@household-agent:example.org")
    assert o.claim("gary", "s1", "t", "matrix", event_id=EVENT, room=ROOM) == to.Claim("agent")


def test_an_event_the_chat_server_does_not_know_or_cannot_say_is_unknown(tmp_path):
    o, chat, _ = origins(tmp_path)
    assert o.claim("gary", "s1", "t", "matrix", event_id="$nope", room=ROOM).why == "not_found"
    chat.say("$wrongroom", room="!other:example.org")
    assert o.claim("gary", "s1", "t", "matrix", event_id="$wrongroom", room=ROOM).why == "bad_event"
    chat.events["$future"] = {"sender": GARY, "room_id": ROOM, "origin_server_ts": int((NOW + 3600) * 1000)}
    assert o.claim("gary", "s1", "t", "matrix", event_id="$future", room=ROOM).why == "bad_event"
    chat.events["$nots"] = {"sender": GARY, "room_id": ROOM}
    assert o.claim("gary", "s1", "t", "matrix", event_id="$nots", room=ROOM).why == "bad_event"

    def down(agent, room, event):
        raise OSError("connection refused")
    o.fetch = down
    assert o.claim("gary", "s1", "t", "matrix", event_id="$x1", room=ROOM).why == "matrix_down"

    def no_login(agent, room, event):
        raise RuntimeError("the agent has no chat login")
    o.fetch = no_login
    assert o.claim("gary", "s1", "t", "matrix", event_id="$x2", room=ROOM).why == "no_login"


def test_an_old_event_is_not_a_request_now(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say("$old", age=to.EVENT_MAX_AGE_S + 60)
    chat.say("$fine", age=to.EVENT_MAX_AGE_S - 60)
    assert o.claim("gary", "s1", "t", "matrix", event_id="$old", room=ROOM).why == "too_old"
    assert o.claim("gary", "s1", "t", "matrix", event_id="$fine", room=ROOM).origin == "person:gary"


def test_an_event_claimed_by_one_session_is_not_another_sessions(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say(EVENT)
    assert o.claim("gary", "s1", "t1", "matrix", event_id=EVENT, room=ROOM).origin == "person:gary"
    assert o.claim("gary", "s2", "t2", "matrix", event_id=EVENT, room=ROOM) == to.Claim("unknown", (), "replayed")
    assert o.claim("bela", "s1", "t3", "matrix", event_id=EVENT, room=ROOM).origin == "person:gary"       # another agent: its own claims


def test_the_same_session_may_claim_again_for_twelve_hours(tmp_path):
    o, chat, clock = origins(tmp_path)
    chat.say(EVENT, age=0)
    assert o.claim("gary", "s1", "t1", "matrix", event_id=EVENT, room=ROOM).origin == "person:gary"
    n = len(chat.asked)
    clock.t += 700                                                            # a long turn: its ticket ran out
    assert o.claim("gary", "s1", "t1", "matrix", event_id=EVENT, room=ROOM).origin == "person:gary"
    clock.t += to.RECLAIM_S - 800                                             # a message re-sent after the model was off
    assert o.claim("gary", "s1", "t2", "matrix", event_id=EVENT, room=ROOM).origin == "person:gary"
    assert len(chat.asked) == n                                               # the first check stands: no second fetch
    clock.t += 200
    assert o.claim("gary", "s1", "t3", "matrix", event_id=EVENT, room=ROOM) == to.Claim("unknown", (), "too_old")
    assert o.claim("gary", "s2", "t3", "matrix", event_id=EVENT, room=ROOM).why == "replayed"


def test_claims_survive_a_restart_and_hold_no_ids(tmp_path):
    o, chat, clock = origins(tmp_path)
    chat.say(EVENT, age=0)
    assert o.claim("gary", "session-one", "t", "matrix", event_id=EVENT, room=ROOM).origin == "person:gary"
    path = tmp_path / to.CLAIMS_FILE
    text = path.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert EVENT not in text and "session-one" not in text and "gary" not in text.replace("person:gary", "") and ROOM not in text
    again, _, _ = origins(tmp_path, clock=clock, chat=chat)
    assert again.claim("gary", "session-two", "t", "matrix", event_id=EVENT, room=ROOM).why == "replayed"
    assert again.claim("gary", "session-one", "t", "matrix", event_id=EVENT, room=ROOM).origin == "person:gary"
    clock.t += to.CLAIMS_KEEP_S + 1
    assert origins(tmp_path, clock=clock, chat=chat)[0]._claims == {}


def test_two_sessions_claiming_at_once_get_one_winner(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say(EVENT)
    results, gate = [], threading.Barrier(2)
    real = chat.__call__

    def slow(agent, room, event):
        gate.wait(5)                                   # both are past the first look when either has fetched
        return real(agent, room, event)
    o.fetch = slow

    def go(sid):
        results.append(o.claim("gary", sid, "t", "matrix", event_id=EVENT, room=ROOM).origin)
    ts = [threading.Thread(target=go, args=(s,)) for s in ("s1", "s2")]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert sorted(results) == ["person:gary", "unknown"]


def test_every_issue_leaves_one_line_of_fixed_words(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say(EVENT)
    got = o.issue("gary", "s1", "turn-0001", "matrix", event_id=EVENT, room=ROOM)
    o.issue("gary", "s1", "turn-0001", "matrix", event_id=EVENT, room=ROOM, renewal=True)
    o.issue("gary", "cron_j1_20261216_090000", "turn-0002", "cron")
    o.issue("gary", "s2", "turn-0003", "matrix", event_id=EVENT, room=ROOM)
    o.issue("gary", "s9", "turn-0004", "reaction-with-an-odd-name!")
    assert got["kind"] == "person" and got["exp"] == int(NOW + ot.TTL_S)
    rows = [json.loads(l) for l in (tmp_path / to.FILE).read_text().splitlines()]
    assert [(r["origin"], r.get("why", ""), r.get("renewal", False)) for r in rows] == [
        ("person", "", False), ("person", "", True), ("job", "no_record", False), ("unknown", "replayed", False),
        ("unknown", "no_event", False)]
    assert all(set(r) <= {"at", "agent", "origin", "platform", "turn", "why", "renewal", "job", "whom", "session", "verified",
                          "timed", "named", "how"} for r in rows)
    assert rows[0]["whom"] == "gary" and rows[0]["session"] == "s1" and "whom" not in rows[3]      # who asked, never what
    assert rows[2]["job"] == "other"                                       # a job that is not one of Logos's own: no name
    text = (tmp_path / to.FILE).read_text()
    for private in (EVENT, ROOM, GARY, "gary:", "person:", WORDS):
        assert private not in text
    assert stat.S_IMODE((tmp_path / to.FILE).stat().st_mode) == 0o600
    assert rows[0] == {"at": NOW, "agent": "gary", "origin": "person", "platform": "matrix", "turn": "turn-0001",
                       "whom": "gary", "session": "s1"}
    assert rows[4]["platform"] == ""                                       # a made-up platform word is not kept


def test_the_log_keeps_fixed_words_whatever_it_is_given():
    out = to.clean({"agent": "gary", "origin": "person:gary", "platform": "matrix", "turn": "x" * 80, "why": "my secret text",
                    "renewal": "yes", "text": WORDS})
    assert out["origin"] == "unknown" and "why" not in out and "renewal" not in out and len(out["turn"]) == 16 and "text" not in out


def test_a_ticket_issued_is_one_the_gateways_key_reads(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say(EVENT)
    got = o.issue("gary", "s1", "turn-1", "matrix", event_id=EVENT, room=ROOM)
    p = ot.read(KEY, got["ticket"], "gary", now=NOW)
    assert p["origin"] == "person:gary" and p["turn"] == "turn-1" and ot.allows(p, "lights") == "ok"
    assert ot.read(KEY, got["ticket"], "bela", now=NOW) is None


# ── the door ─────────────────────────────────────────────────────────────────────────────────────────────────

def door(tmp_path, monkeypatch, bodies, chat_wait=None, make=None, token="good"):
    monkeypatch.setattr(api, "valid", lambda agent, tok, env=None: tok == "good")
    o, chat, clock = make or origins(tmp_path)

    async def run():
        app = web.Application()
        app["fast_home"] = types.SimpleNamespace(env={})
        app[to.KEY] = o
        app.router.add_post(api.PATH, api.handle_agent)
        out = []
        async with TestClient(TestServer(app)) as c:
            for b in bodies:
                r = await c.post(api.PATH, json=b, headers={"Authorization": f"Bearer {token}"})
                out.append((r.status, await r.json()))
        return out
    return asyncio.run(run()), o, chat


def test_the_door_gives_a_ticket_for_a_chat_turn_and_asks_off_the_loop(tmp_path, monkeypatch):
    o, chat, clock = origins(tmp_path)
    chat.say(EVENT)
    main = threading.current_thread()
    got, _, _ = door(tmp_path, monkeypatch, [
        {"agent": "gary", "op": "origin", "session_id": "s1", "turn": "t1", "platform": "matrix", "event_id": EVENT, "room": ROOM}],
        make=(o, chat, clock))
    ((status, out),) = got
    assert status == 200 and out["kind"] == "person" and ot.read(KEY, out["ticket"], "gary", now=NOW)["origin"] == "person:gary"
    assert chat.asked[0][3] is not main                                     # the chat server is asked in a thread, not on the loop


def test_the_door_wants_the_agents_own_token(tmp_path, monkeypatch):
    got, o, chat = door(tmp_path, monkeypatch, [{"agent": "gary", "op": "origin", "session_id": "s1"}], token="forged")
    assert got[0][0] == 403 and not (tmp_path / to.FILE).exists() and chat.asked == []


def test_the_door_for_a_started_run_cron_and_nothing(tmp_path, monkeypatch):
    reg = to.Registry(Clock())
    reg.register("household", "voice-household-pe1-20261216", "speaker:pe1")
    got, _, _ = door(tmp_path, monkeypatch, [
        {"agent": "household", "op": "origin", "session_id": "voice-household-pe1-20261216", "turn": "t1", "platform": "api_server"},
        {"agent": "household", "op": "origin", "session_id": "cron_j9_20261216_090000", "turn": "t2", "platform": "cron"},
        {"agent": "household", "op": "origin", "session_id": "s3", "turn": "t3"},
        {"agent": "household", "op": "origin"},
        {"agent": "household", "op": "origin", "session_id": "x" * 500, "turn": "t" * 500, "platform": "A" * 80,
         "event_id": ["no"], "room": {"no": 1}}], make=origins(tmp_path, registry=reg))
    assert [s for s, _ in got] == [200] * 5
    key = lambda out: ot.read(KEY, out["ticket"], "household", now=NOW)["origin"]            # noqa: E731
    assert [key(o) for _, o in got[:3]] == ["speaker:pe1", "job:other", "unknown"]


def test_a_slow_chat_server_gives_an_unknown_ticket_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(to, "MATRIX_WAIT_S", 0.2)
    o, chat, clock = origins(tmp_path)
    release = threading.Event()

    def slow(agent, room, event):
        release.wait(1.0)
        return chat.events.get(event) or {"errcode": "M_NOT_FOUND"}
    o.fetch = slow
    chat.say(EVENT)
    began = time.monotonic()
    got, _, _ = door(tmp_path, monkeypatch, [{"agent": "gary", "op": "origin", "session_id": "s1", "turn": "t1", "platform": "matrix",
                                              "event_id": EVENT, "room": ROOM}], make=(o, chat, clock))
    release.set()
    assert time.monotonic() - began < 4 and got[0][1]["kind"] == "unknown"
    rows = [json.loads(l) for l in (tmp_path / to.FILE).read_text().splitlines()]
    assert rows[-1]["why"] == "matrix_down"


def test_a_timer_body_loses_the_ticket_at_the_door_and_a_routine_body_keeps_it_for_the_routines_door(tmp_path, monkeypatch):
    from gateway import routines_api, timers_api
    seen = []

    async def fake(app, agent, body):
        seen.append(dict(body))
        return {"done": True}
    monkeypatch.setattr(timers_api, "agent_op", fake)
    monkeypatch.setattr(routines_api, "agent_op", fake)
    got, _, _ = door(tmp_path, monkeypatch, [
        {"agent": "gary", "op": "timer", "action": "set", "seconds": 60, "origin": "ticket"},
        {"agent": "gary", "op": "routine", "action": "delete", "id": "r1", "origin": "ticket"},
        {"agent": "gary", "op": "timer", "action": "list"}])
    assert [s for s, _ in got] == [200, 200, 200]
    assert seen == [{"agent": "gary", "op": "timer", "action": "set", "seconds": 60},
                    {"agent": "gary", "op": "routine", "action": "delete", "id": "r1", "origin": "ticket"},
                    {"agent": "gary", "op": "timer", "action": "list"}]


# ── the services drop the argument ───────────────────────────────────────────────────────────────────────────

def rpc(handle, who, name, args, rid=1):
    req = {"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": name, "arguments": args}}
    return handle(who, req)


def test_the_house_service_treats_a_call_with_a_ticket_as_one_without():
    from gateway import house_service as hs
    from tests.unit import test_house as th
    outs = []
    for extra in ({}, {"_origin": ot.sign(KEY, "household", "person:gary", "t", now=NOW)}, {"_origin": ""}, {"_origin": "x" * 5000}):
        svc, fake = th.service()
        out = hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/call", "params": {
            "name": "set_lights", "arguments": {"targets": ["the kitchen lights"], "on": True, "brightness": 40, **extra}}})
        outs.append((out, fake.services()))
    assert all(o == outs[0] for o in outs) and not outs[0][0]["result"]["isError"] and outs[0][1]
    # the lists too (a change that reads its arguments by name), and a refused call
    for extra in ({}, {"_origin": "t"}):
        svc, _ = th.service(domains=("light", "scene"))
        out = hs.handle_rpc(svc, "household", {"id": 2, "method": "tools/call", "params": {"name": "add_items", "arguments": {
            "list": "Shopping", "items": ["milk"], **extra}}})
        outs.append(out["error"]["message"] if "error" in out else out["result"]["content"][0]["text"])
    assert outs[4] == outs[5]


def test_the_house_service_does_not_pass_the_ticket_to_any_tool():
    from gateway import house_service as hs
    from tests.unit import test_house as th
    svc, _ = th.service()
    seen = {}
    svc.set_lights = lambda agent, targets, on, *a, **k: seen.update(extra=(a, k), targets=targets) or {"ok": True}
    hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/call", "params": {"name": "set_lights", "arguments": {
        "targets": ["a"], "on": True, "_origin": "ticket"}}})
    assert seen["targets"] == ["a"] and "ticket" not in repr(seen)


def test_the_calendar_service_treats_a_call_with_a_ticket_as_one_without():
    from gateway import calendar_service as cs
    from tests.unit import test_calendar_service as tc
    outs = []
    for extra in ({}, {"_origin": ot.sign(KEY, "gary", "job:j1", "t", now=NOW)}, {"_origin": ""}):
        svc = cs.Service(tc.FakeDAV(), tc.agents(), log=lambda m: None, clock=lambda: tc.NOW)
        added = rpc(lambda who, req: cs.handle_rpc(svc, who, req), "gary", "add_event", {
            "calendar": "household", "title": "Dinner", "start": "2026-11-21 19:00", **extra})
        listed = rpc(lambda who, req: cs.handle_rpc(svc, who, req), "gary", "list_events", {"start": "2026-11-21", **extra})
        outs.append((json.loads(added["result"]["content"][0]["text"])["added"]["title"], added["result"]["isError"],
                     json.loads(listed["result"]["content"][0]["text"])["events"][0]["title"],
                     sorted(svc.dav.cals["/household/calendar/"])[0].count("@") >= 0))
    assert outs[0] == outs[1] == outs[2] == ("Dinner", False, "Dinner", True)


def test_the_noticeboard_treats_a_call_with_a_ticket_as_one_without(tmp_path):
    from tests.unit import test_noticeboard as tn
    outs = []
    for i, extra in enumerate(({}, {"_origin": "ticket"}, {"_origin": ""})):
        board = tn.nb.Board(str(tmp_path / f"nb{i}.db"), tn.AGENTS, clock=tn.Clock())
        sent = tn.nb.handle_rpc(board, "gary", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "send_message", "arguments": {"to": "bela", "kind": "question", "text": "Saturday?", **extra}}})
        got = tn.nb.handle_rpc(board, "bela", {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "read_messages", "arguments": extra}})
        outs.append((json.loads(sent["result"]["content"][0]["text"])["status"], sent["result"]["isError"],
                     [m["text"] for m in json.loads(got["result"]["content"][0]["text"])["messages"]]))
    assert outs[0] == outs[1] == outs[2] == ("sent", False, ["Saturday?"])


def test_every_gated_tool_is_a_real_tool_of_its_service():
    from gateway import calendar_service as cs
    from gateway import house_service as hs
    from gateway import noticeboard as nb
    plugin = _plugin_module()
    real = {"house": {t["name"] for t in hs.TOOLS} | {t["name"] for t in hs.PERSONAL_TOOLS},
            "calendar": {t["name"] for t in cs.TOOLS}, "noticeboard": {t["name"] for t in nb.TOOLS}}
    for server, tools in plugin.MCP_GATED.items():
        assert set(tools) <= real[server], (server, set(tools) - real[server])
    fast = _load("logos_fast_home_origin_test", ROOT / "infra" / "agent-plugins" / "logos-fast-home" / "__init__.py")
    assert set(plugin.PLUGIN_GATED) <= {s["name"] for s in (fast.SET_TIMER, fast.CANCEL_TIMER, fast.CREATE_ROUTINE,
                                                            fast.CHANGE_ROUTINE, fast.DELETE_ROUTINE)}
    # no tool that only reads is gated, and no draft proposal (the one thing a non-person may still do to a calendar)
    for read in ("list_lights", "list_scenes", "list_switches", "vacuum_status", "list_items", "list_events", "find_free_time",
                 "propose_event", "discard_draft", "list_drafts", "read_messages", "list_calendars"):
        assert not any(read in tools for tools in plugin.MCP_GATED.values())


def test_the_fast_home_plugin_sends_the_ticket_to_the_door_in_the_body(monkeypatch):
    fast = _load("logos_fast_home_origin_test2", ROOT / "infra" / "agent-plugins" / "logos-fast-home" / "__init__.py")
    sent = []
    monkeypatch.setattr(fast, "_post", lambda body, **kw: sent.append(body) or {"done": True})
    fast.set_timer({"seconds": 60, "label": "pasta", "_origin": "T1", "junk": 1})
    fast.cancel_timer({"all": True, "_origin": "T2"})
    fast.list_timers({"_origin": "T3"})
    fast.create_routine({"phrases": ["tea"], "steps": [{"kind": "say", "text": "x"}], "_origin": "T4"})
    fast.change_routine({"id": "r1", "enabled": False, "_origin": "T5"})
    fast.delete_routine({"id": "r1", "_origin": "T6"})
    fast.set_timer({"seconds": 5})
    fast.set_timer({"seconds": 5, "_origin": ""})
    fast.set_timer({"seconds": 5, "_origin": {"a": 1}})
    assert [b.get("origin") for b in sent] == ["T1", "T2", "T3", "T4", "T5", "T6", None, None, None]
    assert sent[0] == {"op": "timer", "action": "set", "seconds": 60, "label": "pasta", "origin": "T1"}
    assert sent[5] == {"op": "routine", "action": "delete", "id": "r1", "origin": "T6"}
    assert all("_origin" not in b for b in sent)


# ── the plugin ───────────────────────────────────────────────────────────────────────────────────────────────

def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _plugin_module():
    return _load("logos_origin_test_probe", PLUGIN)


class Gateway:
    """The gateway side of the door, as the plugin sees it: a fake that records what it was asked and answers like it."""

    def __init__(self):
        self.asked, self.kind, self.fail, self.n = [], "person", False, 0

    def __call__(self, body):
        self.asked.append(dict(body))
        if self.fail:
            return {}
        self.n += 1
        out = {"ticket": f"ticket-{self.n}", "exp": int(time.time() + 600), "kind": self.kind}
        if body.get("events") and self.kind == "person":            # the gateway picks the first candidate that verifies
            out["event"] = body["events"][0]["event"]
        return out


@pytest.fixture
def op(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for k, v in (("LOGOS_FAST_HOME_TOKEN", "tok"), ("LOGOS_FAST_HOME_URL", "http://door.invalid/x"), ("LOGOS_AGENT_NAME", "gary")):
        monkeypatch.setenv(k, v)
    mod = _plugin_module()
    mod.gw = Gateway()
    mod.convs = {"s1": "agent:main:matrix:dm:" + ROOM, "s2": "agent:main:matrix:dm:" + ROOM}
    monkeypatch.setattr(mod, "_post", mod.gw)
    monkeypatch.setattr(mod, "session_key", lambda sid: mod.convs.get(sid, ""))
    return mod


def admit(op, event=EVENT, text=WORDS, room=ROOM, sender=GARY, key=None, platform="matrix"):
    asyncio.run(op.admitted(session_key=key or "agent:main:matrix:dm:" + room, platform=platform,
                            source={"chat_id": room, "user_id": sender}, message_id=event, text=text))


def tool(op, name="mcp__house__set_lights", args=None, sid="s1", turn="t1"):
    return op.before_tool(tool_name=name, args=args or {"targets": ["a"]}, session_id=sid, turn_id=turn)


def test_the_plugin_registers_three_hooks_and_nothing_else():
    names = []
    ctx = types.SimpleNamespace(register_hook=lambda n, f: names.append(n), register_tool=lambda **k: names.append("tool"))
    _plugin_module().register(ctx)
    assert names == ["post_gateway_admission", "pre_llm_call", "pre_tool_call"]
    import yaml
    meta = yaml.safe_load((PLUGIN.parent / "plugin.yaml").read_text())
    assert meta["name"] == "logos-origin" and meta["provides_hooks"] == names


def test_a_chat_turn_asks_for_the_event_it_answers_and_its_calls_carry_the_ticket(op):
    admit(op)
    assert asyncio.run(op.admitted(session_key="k", platform="matrix", source={}, message_id=EVENT, text="x")) is None   # never consumes
    assert op.turn_starts(session_id="s1", turn_id="t1", user_message=WORDS, platform="matrix") is None
    (ask,) = op.gw.asked
    assert ask == {"op": "origin", "session_id": "s1", "turn": "t1", "platform": "matrix", "parent_session_id": "",
                   "events": [{"event": EVENT, "room": ROOM, "reaction": False, "how": "words"}], "renew": False}
    assert WORDS not in json.dumps(ask) and GARY not in json.dumps(ask)
    assert tool(op) == {"action": "modify", "args": {"_origin": "ticket-1"}}
    assert tool(op, "mcp__house__set_lights", {"_origin": "mine"}) == {"action": "modify", "args": {"_origin": "ticket-1"}}
    assert len(op.gw.asked) == 1                                              # the ticket is kept for the turn


@pytest.mark.parametrize("name", ["mcp__house__set_lights", "mcp__house__activate_scene", "mcp__house__set_switches",
                                  "mcp__house__clean_rooms", "mcp__house__vacuum_control", "mcp__house__add_items",
                                  "mcp__house__remove_items", "mcp__house__delete_list", "mcp__calendar__add_event",
                                  "mcp__calendar__update_event", "mcp__calendar__cancel_event", "mcp__calendar__protect_rest",
                                  "mcp__noticeboard__send_message", "set_timer", "cancel_timer", "create_routine",
                                  "change_routine", "delete_routine", "mcp__calendar__list_events"])   # the one read: the household agent's
def test_these_calls_carry_the_ticket(op, name):
    op.turn_starts(session_id="s1", turn_id="t1", user_message="x", platform="api_server")
    assert tool(op, name)["args"]["_origin"] == "ticket-1"


@pytest.mark.parametrize("name", ["mcp__house__list_lights", "mcp__house__vacuum_status",
                                  "mcp__calendar__propose_event", "mcp__noticeboard__read_messages", "mcp__other__set_lights",
                                  "mcp__calendar__set_lights", "set_lights", "list_timers", "terminal", "send_message", "", None])
def test_other_calls_are_left_alone(op, name):
    op.turn_starts(session_id="s1", turn_id="t1", user_message="x", platform="api_server")
    assert op.before_tool(tool_name=name, args={"_origin": "mine"}, session_id="s1", turn_id="t1") is None


def test_with_no_ticket_the_model_still_cannot_supply_one(op):
    op.gw.fail = True
    op.turn_starts(session_id="s1", turn_id="t1", user_message="x", platform="matrix")
    assert tool(op, args={"_origin": "forged"}) == {"action": "modify", "args": {"_origin": ""}}
    assert op.before_tool(tool_name="mcp__house__set_lights", args={}, session_id=None, turn_id=None) == \
        {"action": "modify", "args": {"_origin": ""}}                         # no session at all


def test_a_gateway_that_cannot_be_reached_never_stops_a_turn(op, monkeypatch):
    def boom(body):
        raise RuntimeError("unexpected")
    monkeypatch.setattr(op, "_post", boom)
    assert op.turn_starts(session_id="s1", turn_id="t1", user_message="x", platform="matrix") is None
    assert tool(op)["args"]["_origin"] == ""
    monkeypatch.setattr(op, "_post", lambda b: (_ for _ in ()).throw(OSError("down")))
    assert tool(op, sid="s9", turn="t9") == {"action": "modify", "args": {"_origin": ""}}


def test_the_plugin_without_logos_settings_asks_nothing(monkeypatch, tmp_path):
    for k in ("LOGOS_FAST_HOME_TOKEN", "LOGOS_FAST_HOME_URL", "LOGOS_AGENT_NAME"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    mod = _plugin_module()
    asked = []
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda *a, **k: asked.append(a))
    assert mod.turn_starts(session_id="s1", turn_id="t1", user_message="x", platform="matrix") is None
    assert mod.before_tool(tool_name="mcp__house__set_lights", args={}, session_id="s1", turn_id="t1") == \
        {"action": "modify", "args": {"_origin": ""}} and asked == []


def test_a_turn_that_outlasts_its_ticket_asks_again_for_the_same_session_and_turn(op, monkeypatch):
    admit(op)
    op.turn_starts(session_id="s1", turn_id="t1", user_message=WORDS, platform="matrix")
    assert tool(op)["args"]["_origin"] == "ticket-1"
    key = ("s1", "t1")
    op._turns[key]["exp"] = time.time() + op.RENEW_S - 5                      # nearly out
    op._turns[key]["asked"] -= 100
    assert tool(op)["args"]["_origin"] == "ticket-2"
    renew = op.gw.asked[1]
    assert (renew["session_id"], renew["turn"], [e["event"] for e in renew["events"]], renew["renew"]) == ("s1", "t1", [EVENT], True)
    op._turns[key]["exp"] = time.time() + 400
    assert tool(op)["args"]["_origin"] == "ticket-2" and len(op.gw.asked) == 2          # plenty left: not asked
    # asked again, the gateway cannot be reached: the old ticket is used while it is good, then none
    op.gw.fail = True
    op._turns[key]["exp"] = time.time() + 30
    op._turns[key]["asked"] -= 100
    assert tool(op)["args"]["_origin"] == "ticket-2"
    op._turns[key]["exp"] = time.time() - 1
    op._turns[key]["asked"] -= 100
    assert tool(op)["args"]["_origin"] == ""


def test_the_plugin_does_not_ask_on_every_call_when_the_gateway_is_down(op):
    op.gw.fail = True
    op.turn_starts(session_id="s1", turn_id="t1", user_message="x", platform="matrix")
    for _ in range(5):
        tool(op)
    assert len(op.gw.asked) == 1                                              # one start, no retry within the pause


def test_an_unknown_ticket_is_asked_for_again_later(op):
    op.gw.kind = "unknown"
    op.turn_starts(session_id="s1", turn_id="t1", user_message="x", platform="matrix")
    tool(op)
    assert len(op.gw.asked) == 1
    op._turns[("s1", "t1")]["at"] -= 60
    op._turns[("s1", "t1")]["asked"] -= 60
    op.gw.kind = "person"
    assert tool(op)["args"]["_origin"] == "ticket-2" and op._turns[("s1", "t1")]["kind"] == "person"


def test_turns_in_different_conversations_do_not_share_a_ticket(op):
    admit(op, event="$a", text="one", room="!a:example.org")
    admit(op, event="$b", text="two", room="!b:example.org")
    op.convs.update(sa="agent:main:matrix:dm:!a:example.org", sb="agent:main:matrix:dm:!b:example.org")
    op.turn_starts(session_id="sa", turn_id="t1", user_message="one", platform="matrix")
    op.turn_starts(session_id="sb", turn_id="t1", user_message="two", platform="matrix")
    op.turn_starts(session_id="sa", turn_id="t2", user_message="x", platform="cron")
    assert [(a["session_id"], a["turn"], [e["event"] for e in a["events"]]) for a in op.gw.asked] == [
        ("sa", "t1", ["$a"]), ("sb", "t1", ["$b"]), ("sa", "t2", [])]
    assert {tool(op, sid="sa", turn="t1")["args"]["_origin"], tool(op, sid="sb", turn="t1")["args"]["_origin"],
            tool(op, sid="sa", turn="t2")["args"]["_origin"]} == {"ticket-1", "ticket-2", "ticket-3"}
    assert tool(op, sid="sa", turn="t1")["args"]["_origin"] == "ticket-1"


def test_a_cron_turn_a_helper_and_a_started_run_send_no_event(op):
    admit(op)
    op.turn_starts(session_id="s1", turn_id="t1", user_message=WORDS, platform="cron")
    op.turn_starts(session_id="s2", turn_id="t2", user_message=WORDS, platform="subagent", parent_session_id="s1")
    op.turn_starts(session_id="voice-x", turn_id="t3", user_message=WORDS, platform="api_server")
    assert [(a["platform"], a["parent_session_id"], a["events"]) for a in op.gw.asked] == [
        ("cron", "", []), ("subagent", "s1", []), ("api_server", "", [])]


def events_of(op, n=-1):
    return [e["event"] for e in op.gw.asked[n]["events"]]


def test_the_plugin_offers_the_words_matched_message_first_then_the_others_and_the_gateway_picks(op):
    admit(op, event="$m1", text="first one")
    admit(op, event="$m2", text="second one")
    admit(op, event="$m3", text="third one")
    op.turn_starts(session_id="s1", turn_id="t1", user_message="[Speaker: x] second one", platform="matrix")
    assert events_of(op) == ["$m2", "$m1", "$m3"]                    # the words first, then the others, oldest first
    op.turn_starts(session_id="s1", turn_id="t2", user_message="a photo, no words", platform="matrix")
    assert events_of(op) == ["$m1", "$m3"]                           # $m2 was taken (the gateway picked it)
    op.turn_starts(session_id="s1", turn_id="t3", user_message="something else", platform="matrix")
    assert events_of(op) == ["$m3"]                                  # offered, never claimed on a guess: Logos decides


def hows_of(op, n=-1):
    return [e["how"] for e in op.gw.asked[n]["events"]]


def test_each_candidate_says_how_it_was_found_and_a_renewal_keeps_it(op):
    admit(op, event="$m1", text="first one")
    admit(op, event="$m2", text="second one")
    op.turn_starts(session_id="s1", turn_id="t1", user_message="second one", platform="matrix")
    assert events_of(op) == ["$m2", "$m1"] and hows_of(op) == ["words", "recent"]
    op.turn_starts(session_id="s1", turn_id="t2", user_message="second one", platform="matrix")      # sent again
    assert events_of(op) == ["$m2", "$m1"] or events_of(op) == ["$m2"]
    assert hows_of(op)[0] == "again"
    op._turns[("s1", "t1")]["exp"] = time.time() + op.RENEW_S - 5
    op._turns[("s1", "t1")]["asked"] -= 100
    tool(op)
    assert hows_of(op, -1) == ["words"]                                # the renewal names the event Logos picked, and how
    from logos_note import note_reaction
    note_reaction(ROOM, "$m3", "$reaction9")
    admit(op, event="$m3", text="Explain that more.")
    op.turn_starts(session_id="s2", turn_id="t3", user_message="Explain that more.", platform="matrix")
    assert hows_of(op)[0] == "reaction"


def test_a_message_logos_did_not_pick_stays_open_and_at_most_five_are_offered(op):
    op.gw.kind = "unknown"                                           # the gateway picked none of them
    for i in range(8):
        admit(op, event=f"$m{i}", text=f"message {i}")
    op.turn_starts(session_id="s1", turn_id="t1", user_message="message 6", platform="matrix")
    assert events_of(op) == ["$m6", "$m0", "$m1", "$m2", "$m3"]
    assert not any(r["used"] for r in op._admitted["agent:main:matrix:dm:" + ROOM])
    assert tool(op)["args"]["_origin"] == "ticket-1" and len(op.gw.asked) == 1       # (an unknown one is asked again later)


def test_a_renewal_asks_about_the_event_logos_picked_only(op):
    admit(op, event="$m1", text="first one")
    admit(op, event="$m2", text="second one")
    op.turn_starts(session_id="s1", turn_id="t1", user_message="second one", platform="matrix")
    op._turns[("s1", "t1")]["exp"] = time.time() + op.RENEW_S - 5
    op._turns[("s1", "t1")]["asked"] -= 100
    tool(op)
    assert events_of(op, 0) == ["$m2", "$m1"] and events_of(op, 1) == ["$m2"] and op.gw.asked[1]["renew"] is True


def test_a_message_re_sent_after_an_outage_is_the_same_event_first_and_a_reaction_turn_without_a_hint_offers_nothing_new(op):
    admit(op)
    op.turn_starts(session_id="s1", turn_id="t1", user_message=WORDS, platform="matrix")
    op.turn_starts(session_id="s1", turn_id="t2", user_message=WORDS, platform="matrix")                  # hermes /retry: same words
    op.turn_starts(session_id="s1", turn_id="t3", user_message="Explain that more.", platform="matrix")    # a reaction's turn
    assert [[e["event"] for e in a["events"]] for a in op.gw.asked] == [[EVENT], [EVENT], []]


def test_a_late_message_that_matches_nothing_is_not_offered_to_a_later_turn(op):
    admit(op, text="hello")
    op._admitted["agent:main:matrix:dm:" + ROOM][0]["at"] -= op.LATE_S + 5
    op.turn_starts(session_id="s1", turn_id="t1", user_message="not the words", platform="matrix")
    assert op.gw.asked[0]["events"] == []


def test_a_turn_a_reaction_started_offers_the_reactions_own_event(op):
    from logos_note import note_reaction
    note_reaction(ROOM, "$agentmessage", "$reaction1")               # logos-reactions, just before it starts the turn
    admit(op, event="$agentmessage", text="Explain that more.")
    op.turn_starts(session_id="s1", turn_id="t1", user_message="Explain that more.", platform="matrix")
    assert op.gw.asked[0]["events"] == [{"event": "$reaction1", "room": ROOM, "reaction": True, "how": "reaction"}]
    assert tool(op)["args"]["_origin"] == "ticket-1"
    admit(op, event="$again", text="Explain another thing.")         # no reaction behind: the message itself
    op.turn_starts(session_id="s1", turn_id="t2", user_message="Explain another thing.", platform="matrix")
    assert op.gw.asked[1]["events"] == [{"event": "$again", "room": ROOM, "reaction": False, "how": "words"}]


def test_a_noted_reaction_is_taken_once_and_forgotten():
    import logos_note as ln
    ln.note_reaction(ROOM, "$m", "$r")
    assert ln.take_reaction(ROOM, "$m") == "$r" and ln.take_reaction(ROOM, "$m") == ""
    ln.note_reaction(ROOM, "$m", "not-an-event")
    ln.note_reaction("", "$m", "$r")
    assert ln.take_reaction(ROOM, "$m") == "" and ln.take_reaction("", "$m") == ""
    ln.note_reaction(ROOM, "$m", "$r")
    ln._REACTIONS[(ROOM, "$m")] = ("$r", time.time() - ln.REACTION_KEEP_S - 1)
    assert ln.take_reaction(ROOM, "$m") == ""


def test_only_matrix_messages_are_noted_and_only_some(op):
    admit(op, platform="api_server")
    admit(op, event="not-an-event")
    asyncio.run(op.admitted(session_key=None, platform="matrix", source={"chat_id": ROOM}, message_id=EVENT, text="x"))
    asyncio.run(op.admitted(session_key="k", platform="matrix", source=None, message_id=EVENT, text="x"))
    assert op._admitted == {}
    for i in range(op.KEEP + 20):
        admit(op, event=f"$e{i}", key=f"conv-{i}")
    assert len(op._admitted) <= op.KEEP


def test_nothing_the_plugin_sends_has_words_in_it(op):
    admit(op)
    op.turn_starts(session_id="s1", turn_id="t1", user_message=WORDS, platform="matrix")
    tool(op)
    assert all(WORDS not in json.dumps(a) for a in op.gw.asked)


# ── where the gateway registers the runs it starts ───────────────────────────────────────────────────────────

@pytest.fixture
def fresh_registry(monkeypatch):
    reg = to.Registry()
    monkeypatch.setattr(to, "TURNS", reg)
    return reg


def test_the_speaker_registers_its_session_before_the_run(fresh_registry, tmp_path, monkeypatch):
    from tests.unit import test_voice_converse as tv
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    client = tv.FakeClient([tv.ev("run_completed", "Done.")])
    links = tv.FakeLinks(client)

    def app():
        a = web.Application()
        a["agent_links"] = links
        tv.vc.register(a)
        return a
    status, _ = tv._post(app, {"Authorization": f"Bearer {tv.vc.token()}"}, {"text": "turn the lights on", "device_id": "pe1"})
    assert status == 200
    assert client.started and {fresh_registry.get("household", kw["session_id"]) for _, kw in client.started} == {("speaker:pe1", ())}


def test_the_probe_is_a_job_not_a_person(fresh_registry, tmp_path, monkeypatch):
    from tests.unit import test_voice_converse as tv
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    c = tv.FakeClient([tv.ev("run_completed", "Friday.")])
    asyncio.run(tv.vc.run_probe({"agent_links": tv.FakeLinks(c), "voice_stats": tv.vc.Stats()}))
    assert {fresh_registry.get("household", kw["session_id"]) for _, kw in c.started} == {("job:probe", ())}


def test_a_parked_routine_step_is_the_routine_with_what_its_maker_may(fresh_registry, tmp_path, monkeypatch):
    from tests.unit import test_routine_waits as trw
    app, f, model, client, house = trw._setup(tmp_path, monkeypatch)
    a = trw._make(app, [trw.CINEMA, trw.ASK])                                  # made by a person
    asyncio.run(trw.api.start(app, "household", trw.HOUSEHOLD, a, "movie time", chat="!film:example.org"))
    model.ok = True
    assert asyncio.run(trw.rw.look(app)) == 1
    ((_, kw),) = client.started
    assert fresh_registry.get("household", kw["session_id"]) == (f"routine:{a['id']}", tuple(sorted(ot.FAMILIES)))


def test_a_parked_step_of_a_routine_an_agent_made_may_do_nothing(fresh_registry, tmp_path, monkeypatch):
    from tests.unit import test_routine_waits as trw
    app, f, model, client, house = trw._setup(tmp_path, monkeypatch)
    parts = trw.api.prepare(app, "household", trw.HOUSEHOLD, {"name": "By agent", "trigger": {"kind": "phrase", "phrases": ["by agent"]},
                                                           "steps": [trw.CINEMA, trw.ASK]})
    a = trw.api.store(app, "household").create(parts, {"kind": "agent", "name": "household"})
    asyncio.run(trw.api.start(app, "household", trw.HOUSEHOLD, a, "by agent", chat="!film:example.org"))
    model.ok = True
    assert asyncio.run(trw.rw.look(app)) == 1
    ((_, kw),) = client.started
    assert fresh_registry.get("household", kw["session_id"]) == (f"routine:{a['id']}", ())


# ── the gateway picks among the candidates ──────────────────────────────────────────────────────────────────────

def cand(*events, reaction=()):
    return [to.Candidate(e, ROOM, e in reaction) for e in events]


def test_the_gateway_takes_the_first_candidate_that_is_a_persons(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say("$stranger", sender="@stranger:example.org")
    chat.say("$other", sender="@household-agent:example.org")
    chat.say("$mine")
    chat.say("$mine2")
    got = o.claim("gary", "s1", "t", "matrix", events=cand("$stranger", "$mine", "$mine2"))
    assert got == to.Claim("person:gary", event="$mine")
    assert [e for _, _, e, _ in chat.asked] == ["$stranger", "$mine"]               # it stops at the first that counts
    assert o.claim("gary", "s2", "t", "matrix", events=cand("$mine", "$mine2")) == to.Claim("person:gary", event="$mine2")   # $mine is s1's


def test_with_no_candidate_that_counts_nothing_is_guessed(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say("$stranger", sender="@stranger:example.org")
    chat.say("$agent", sender="@household-agent:example.org")
    assert o.claim("gary", "s1", "t", "matrix", events=cand("$stranger", "$nope")) == to.Claim("unknown", (), "sender_not_person")
    assert o.claim("gary", "s1", "t", "matrix", events=cand("$stranger", "$agent")) == to.Claim("agent")
    assert o.claim("gary", "s1", "t", "matrix", events=[]).why == "no_event"


def test_no_more_than_five_candidates_are_fetched(tmp_path):
    o, chat, _ = origins(tmp_path)
    for i in range(9):
        chat.say(f"$s{i}", sender="@stranger:example.org")
    chat.say("$last")
    o.claim("gary", "s1", "t", "matrix", events=cand(*[f"$s{i}" for i in range(9)], "$last"))
    assert len(chat.asked) == to.MAX_CANDIDATES
    assert to.candidates([{"event": f"$e{i}", "room": ROOM} for i in range(30)]) == cand(*[f"$e{i}" for i in range(5)])
    assert to.candidates("nope") == [] and to.candidates([1, None, {"event": "$a"}]) == [to.Candidate("$a", "")]


def test_a_reaction_is_a_persons_event_when_it_is_one_and_offered_as_one(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say("$r1")
    chat.events["$r1"]["type"] = "m.reaction"
    chat.say("$msg")
    chat.events["$msg"]["type"] = "m.room.message"
    chat.say("$agentr", sender="@household-agent:example.org")
    chat.events["$agentr"]["type"] = "m.reaction"
    assert o.claim("gary", "s2", "t", "matrix", events=cand("$r1")).why == "bad_event"                  # a reaction offered as a message
    assert o.claim("gary", "s1", "t", "matrix", events=cand("$r1", reaction=("$r1",))) == to.Claim("person:gary", event="$r1")
    assert o.claim("gary", "s3", "t", "matrix", events=cand("$msg", reaction=("$msg",))).why == "bad_event"   # a message offered as a reaction
    assert o.claim("gary", "s4", "t", "matrix", events=cand("$agentr", reaction=("$agentr",))) == to.Claim("agent")
    assert o.claim("gary", "s5", "t", "matrix", events=cand("$r1", reaction=("$r1",))).why == "replayed"   # one reaction, one turn


def test_the_gateway_keeps_how_the_event_was_found_for_a_persons_turn_only(tmp_path):
    o, chat, _ = origins(tmp_path)
    chat.say("$a")
    chat.say("$b", sender="@household-agent:example.org")
    got = o.claim("gary", "s1", "t", "matrix", events=[to.Candidate("$a", ROOM, False, "recent")])
    assert got == to.Claim("person:gary", event="$a", how="recent")
    assert o.claim("gary", "s2", "t", "matrix", events=[to.Candidate("$b", ROOM, False, "words")]) == to.Claim("agent")
    assert o.claim("gary", "s3", "t", "matrix", events=cand("$gone")).how == ""
    assert to.candidates([{"event": "$a", "room": ROOM, "how": "words"}, {"event": "$c", "room": ROOM}]) == [
        to.Candidate("$a", ROOM, False, "words"), to.Candidate("$c", ROOM)]
    chat.say("$d")
    o.issue("gary", "s4", "t4", "matrix", events=[to.Candidate("$d", ROOM, False, "again")])
    o.issue("gary", "s5", "t5", "matrix", events=[to.Candidate("$gone", ROOM, False, "words")])
    rows = [json.loads(l) for l in (tmp_path / to.FILE).read_text().splitlines()]
    assert [r.get("how") for r in rows] == ["again", None]                      # a turn nobody vouched for has no "how"
    assert to.clean({"origin": "person", "how": "recent"})["how"] == "recent"
    assert "how" not in to.clean({"origin": "person", "how": "my message"}) and "how" not in to.clean({"origin": "speaker", "how": "words"})


def test_the_counts_say_how_person_turns_were_matched(tmp_path):
    rows = [to.clean({"at": NOW - 60 * i, "agent": "gary", "origin": o, "turn": f"t{i}", "how": h})
            for i, (o, h) in enumerate([("person", "words"), ("person", "words"), ("person", "recent"), ("speaker", "words"), ("person", "")])]
    out = to.counts(rows, [("gary", "Gary"), ("household", "House")], NOW)
    assert out["agents"][0]["how"] == {"words": 2, "recent": 1} and out["agents"][1]["how"] == {}


def test_the_door_takes_candidates_and_says_which_it_picked(tmp_path, monkeypatch):
    o, chat, clock = origins(tmp_path)
    chat.say("$stranger", sender="@stranger:example.org")
    chat.say(EVENT)
    got, _, _ = door(tmp_path, monkeypatch, [
        {"agent": "gary", "op": "origin", "session_id": "s1", "turn": "t1", "platform": "matrix",
         "events": [{"event": "$stranger", "room": ROOM}, {"event": EVENT, "room": ROOM}]}], make=(o, chat, clock))
    ((status, out),) = got
    assert status == 200 and out["kind"] == "person" and out["event"] == EVENT


# ── the log names Logos's own jobs, and counts ──────────────────────────────────────────────────────────────────

def test_a_job_is_named_in_the_log_only_when_it_is_one_of_logos_own(tmp_path):
    o, _, _ = origins(tmp_path)
    o.jobs.set_own("gary", "morning-briefing", "Brief.", "0 7 * * *", "UTC")
    o.issue("gary", "local-abc", "t1", "cron", job="morning-briefing", evidence=ev("Brief.", "direct"))
    o.issue("gary", "local-abc", "t2", "cron", job="someones reminder to call mum", evidence=ev("x"))
    o.issue("gary", "local-abc", "t3", "cron")
    o.issue("gary", "local-abc", "t4", "cron", job="person:gary")
    o.issue("gary", "local-abc", "t5", "cron", job="morning-briefing", evidence=ev("Something else."))
    rows = [json.loads(l) for l in (tmp_path / to.FILE).read_text().splitlines()]
    assert [r["job"] for r in rows] == ["morning-briefing", "other", "other", "other", "other"]
    assert [r.get("why", "") for r in rows] == ["", "no_record", "no_record", "no_record", "changed"]
    assert rows[0]["verified"] is True and "verified" not in rows[4] and rows[4]["named"] == "morning-briefing"
    assert to.clean({"origin": "person", "job": "consolidate"}).get("job") is None
    assert to.clean({"origin": "job", "job": "other", "why": "off_time"})["why"] == "off_time"
    assert "why" not in to.clean({"origin": "unknown", "why": "changed"}) and "why" not in to.clean({"origin": "job", "why": "replayed"})
    assert to.job_label("probe") == "probe" and to.job_label("../x") == "other" and to.job_label(None) == "other"


def test_the_counts_are_per_agent_by_kind_with_reasons_and_job_names(tmp_path):
    o, chat, clock = origins(tmp_path)
    chat.say(EVENT)
    o.issue("gary", "s1", "t1", "matrix", events=cand(EVENT))
    o.issue("gary", "s1", "t1", "matrix", events=cand(EVENT), renewal=True)                  # a renewal is not a turn
    o.issue("gary", "s2", "t2", "matrix", events=cand(EVENT))                               # replayed
    o.issue("gary", "s9", "t9", "matrix")                                                   # no event
    o.jobs.set_own("gary", "consolidate", "Tidy.", "0 3 * * *", "UTC")
    o.issue("gary", "j1", "t3", "cron", job="consolidate", evidence=ev("Tidy.", "direct"))
    o.issue("gary", "j2", "t4", "cron", job="mine", evidence=ev("x"))
    o.issue("gary", "j3", "t5", "cron", job="consolidate", evidence=ev("Tidy, differently."))     # a changed one
    o.issue("gary", "j4", "t6", "cron", job="consolidate", evidence=ev("Tidy, differently!"))     # ... the same job again
    clock.t += 2 * 86400
    o.issue("gary", "s10", "t10", "matrix")
    o.issue("bela", "s11", "t11", "cron")
    out = to.counts(o.observed.recent(7), [("gary", "Gary's agent"), ("household", "Household")], clock())
    gary, house = out["agents"]
    assert gary["name"] == "gary" and gary["display_name"] == "Gary's agent"
    assert gary["week"] == {"person": 1, "unknown": 3, "job": 4} and gary["day"] == {"unknown": 1}
    assert gary["why"] == {"replayed": 1, "no_event": 2} and gary["jobs"] == {"consolidate": 1, "other": 3}
    assert gary["changed"] == 1 and house["changed"] == 0                   # jobs whose instructions changed, not turns
    assert house["week"] == {} and out["kinds"] == list(to.KINDS)
    blob = json.dumps(out)
    assert "t1" not in blob.replace("t10", "") and "s1" not in blob and EVENT not in blob


def test_a_turn_that_got_a_better_ticket_on_retry_counts_once_as_what_it_became(tmp_path):
    o, chat, clock = origins(tmp_path)
    o.issue("gary", "s1", "t1", "matrix", events=cand("$late"))                              # the chat server did not know it yet
    chat.say("$late")
    clock.t += 20
    o.issue("gary", "s1", "t1", "matrix", events=cand("$late"), renewal=True)
    assert to.counts(o.observed.recent(7), [("gary", "G")], clock())["agents"][0]["week"] == {"person": 1}


# ── the origins page's route ─────────────────────────────────────────────────────────────────────────────────────

def test_the_origins_route_is_counts_for_admins_only(tmp_path, monkeypatch):
    from gateway import agent_chat, permissions as perms
    from gateway import dashboard_api as d
    o, chat, clock = origins(tmp_path, clock=Clock(time.time()))
    o.jobs.set_own("gary", "consolidate", "Tidy.", "0 3 * * *", "UTC")
    o.issue("gary", "j1", "t1", "cron", job="consolidate", evidence=ev("Tidy.", "direct"))
    users = {"admin": {"username": "sam", "role": "admin"}, "member": {"username": "bela", "role": "member"}}
    monkeypatch.setattr(d, "_user", lambda request: users[request.headers["X-Who"]])
    monkeypatch.setattr(agent_chat, "runtime_of", lambda backend: types.SimpleNamespace(env={}))
    monkeypatch.setattr(agent_chat, "sync_definitions", lambda runtime, db: {"gary": ["gary"], "household": []})
    monkeypatch.setattr(perms, "load_agents", lambda runtime: {"gary": {"display_name": "Gary's agent"}, "household": {}})
    monkeypatch.setattr(d, "auth_db", None, raising=False)

    async def run():
        app = web.Application()
        app[to.KEY] = o
        app.router.add_get("/api/v2/permissions/origins", perms.handle_origins)
        async with TestClient(TestServer(app)) as c:
            a = await c.get("/api/v2/permissions/origins", headers={"X-Who": "admin"})
            m = await c.get("/api/v2/permissions/origins", headers={"X-Who": "member"})
            return a.status, await a.json(), m.status
    status, out, member = asyncio.run(run())
    assert status == 200 and member == 403
    assert [a["name"] for a in out["agents"]] == ["gary", "household"]
    assert out["agents"][0]["jobs"] == {"consolidate": 1} and out["agents"][0]["display_name"] == "Gary's agent"
    assert out["job_labels"] == {"consolidate": d.JOB_LABELS["consolidate"]} and out["agents"][0]["changed"] == 0


# ── every sandboxed agent reaches the door for its ticket, and for nothing else ────────────────────────────────

def test_an_agent_without_lights_or_timers_still_gets_the_door_for_tickets_only():
    assert api.uses_door({}) and api.uses_door({"sandbox": True, "timers": False}) and not api.uses_door({"sandbox": False})
    assert not api.uses_quick({"timers": False}) and api.uses_quick({}) and not api.uses_quick({"sandbox": False})


def test_the_door_gives_a_tickets_only_agent_the_ticket_and_nothing_else(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "valid", lambda agent, tok, env=None: tok == "good")
    o, chat, clock = origins(tmp_path)

    async def run():
        app = web.Application()
        app["fast_home"] = types.SimpleNamespace(env={}, definition=lambda agent: {"name": agent, "timers": False})
        app[to.KEY] = o
        app.router.add_post(api.PATH, api.handle_agent)
        out = []
        async with TestClient(TestServer(app)) as c:
            for b in ({"agent": "sam", "op": "origin", "session_id": "s1", "platform": "cron"},
                      {"agent": "sam", "op": "timer", "action": "list"}, {"agent": "sam", "op": "try", "text": "lights off"},
                      {"agent": "sam", "op": "routine", "action": "list"}, {"agent": "sam", "op": "wait"}):
                r = await c.post(api.PATH, json=b, headers={"Authorization": "Bearer good"})
                out.append(r.status)
        return out
    assert asyncio.run(run()) == [200, 403, 403, 403, 403]


def test_the_fast_home_plugin_offers_nothing_to_an_agent_with_the_ticket_scope(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("fh_scope_probe", ROOT / "infra" / "agent-plugins" / "logos-fast-home" / "__init__.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    spec.loader.exec_module(mod)
    for k, v in (("LOGOS_FAST_HOME_TOKEN", "t"), ("LOGOS_FAST_HOME_URL", "http://door.invalid/x"), ("LOGOS_AGENT_NAME", "sam")):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("LOGOS_FAST_HOME_SCOPE", raising=False)
    assert mod.available() is True
    monkeypatch.setenv("LOGOS_FAST_HOME_SCOPE", "origin")
    assert mod.available() is False and not any(mod.settings().values())
    monkeypatch.delenv("LOGOS_FAST_HOME_SCOPE")
    for k in ("LOGOS_FAST_HOME_TOKEN", "LOGOS_FAST_HOME_URL", "LOGOS_AGENT_NAME"):
        monkeypatch.delenv(k)
    (tmp_path / ".env").write_text("LOGOS_FAST_HOME_TOKEN=t\nLOGOS_FAST_HOME_URL=http://door.invalid/x\nLOGOS_AGENT_NAME=sam\n"
                                   "LOGOS_FAST_HOME_SCOPE=origin\n")
    assert mod.available() is False


# ── who made a routine ───────────────────────────────────────────────────────────────────────────────────────────

def test_a_routine_made_in_a_persons_turn_says_so_and_one_made_otherwise_does_not(tmp_path):
    from gateway import routines_api as ra
    o, chat, _ = origins(tmp_path)
    app = {to.KEY: o}
    sign = lambda origin, agent="gary", **kw: ot.sign(KEY, agent, origin, "t", now=time.time(), **kw)      # noqa: E731
    assert ra.asked_by_person(app, "gary", sign("person:gary")) is True
    assert ra.asked_by_person(app, "gary", sign("speaker:assist_satellite.kitchen")) is True
    assert ra.asked_by_person(app, "gary", sign("accepted:12")) is True
    for no in (sign("job:consolidate"), sign("unknown"), sign("agent"), sign("routine:a1", may=["lights"]), sign("person:gary", "bela"),
               "", None, "forged.ticket", ot.sign(KEY, "gary", "person:gary", "t", now=time.time() - 3600)):
        assert ra.asked_by_person(app, "gary", no) is False
    assert ra.asked_by_person({}, "gary", sign("person:gary")) is False                     # no way to read a ticket: no claim of one


def _agent_made(tmp_path, monkeypatch, origin):
    """A routine the agent makes through the door, in a turn with this origin (None: no ticket), and the parked step of it."""
    from tests.unit import test_routine_waits as trw
    app, f, model, client, house = trw._setup(tmp_path, monkeypatch)
    o, _, _ = origins(tmp_path / "origin", clock=Clock(time.time()))
    app[to.KEY] = o
    body = {"action": "create", "name": "By agent", "phrases": ["by agent"], "steps": [trw.CINEMA, trw.ASK]}
    if origin:
        body["origin"] = ot.sign(KEY, "household", origin, "t", now=time.time())
    out = asyncio.run(trw.api.agent_op(app, "household", body))
    assert out["done"] is True, out
    return trw, app, model, client, trw.api.store(app, "household").all()[0]


@pytest.mark.parametrize("origin,asked", [("person:gary", True), ("speaker:assist_satellite.kitchen", True), ("job:consolidate", False),
                                          ("unknown", False), ("agent", False), (None, False)])
def test_a_routine_the_agent_makes_records_whether_a_persons_turn_was_behind_it(fresh_registry, tmp_path, monkeypatch, origin, asked):
    trw, app, model, client, a = _agent_made(tmp_path, monkeypatch, origin)
    assert a["by"] == {"kind": "agent", "name": "household", "asked": asked}
    asyncio.run(trw.api.start(app, "household", trw.HOUSEHOLD, a, "by agent", chat="!film:example.org"))
    model.ok = True
    assert asyncio.run(trw.rw.look(app)) == 1
    ((_, kw),) = client.started
    assert fresh_registry.get("household", kw["session_id"]) == (f"routine:{a['id']}", tuple(sorted(ot.FAMILIES)) if asked else ())


def test_an_agent_that_changes_a_routine_leaves_its_maker_and_its_own_hand_is_kept_beside(tmp_path, monkeypatch):
    trw, app, model, client, a = _agent_made(tmp_path, monkeypatch, "person:gary")
    st = trw.api.store(app, "household")
    mine = st.change(a["id"], {"enabled": False}, {"kind": "agent", "name": "household", "asked": False})
    assert mine["by"] == a["by"] and mine["touched"] == {"kind": "agent", "name": "household", "asked": False}
    assert st.all()[0]["touched"] == mine["touched"]
    assert "touched" not in st.change(a["id"], {"enabled": True})                            # a person's edit on the page takes it off
    old = trw.ro.check_by({"kind": "agent", "name": "household"})                           # a routine from before: no `asked`
    assert old == {"kind": "agent", "name": "household"}
    assert trw.ro.check_by({"kind": "agent", "name": "household", "asked": "yes"}) == old


# ── timed jobs: Logos's record decides (gateway/job_records.py) ────────────────────────────────────────────────────

import datetime as _dt

SCHEDULED = "2026-12-16T09:00:00+00:00"
AT_NINE = _dt.datetime(2026, 12, 16, 9, 1, tzinfo=_dt.timezone.utc).timestamp()


def at_nine(tmp_path, schedule="0 9 * * *", tz="UTC", prompt="Say good morning.", script=""):
    o, chat, clock = origins(tmp_path, clock=Clock(AT_NINE))
    o.jobs.set_own("gary", "morning-briefing", prompt, schedule, tz, script)
    return o, clock


def job(o, evidence, name="morning-briefing", agent="gary"):
    return o.claim(agent, "local-abc", "t", "cron", job=name, evidence=evidence)


def test_a_job_that_matches_logos_record_in_name_instructions_and_time_is_verified(tmp_path):
    o, _ = at_nine(tmp_path)
    got = job(o, ev("Say good morning.", scheduled=SCHEDULED))
    assert got.origin == "job:morning-briefing" and got.verified and got.timed and got.why == ""
    assert got.may == ()


def test_the_name_alone_is_not_enough_and_an_unknown_name_is_no_record(tmp_path):
    o, _ = at_nine(tmp_path)
    assert job(o, {}).why == "no_record" and job(o, {}).origin == "job:other"                  # no fingerprint sent
    assert job(o, {"fingerprint": "nonsense"}).why == "no_record"
    assert job(o, ev("Say good morning.", scheduled=SCHEDULED), name="invented").origin == "job:other"
    assert job(o, ev("Say good morning.", scheduled=SCHEDULED), name="invented").why == "no_record"
    assert job(o, ev("Say good morning.", scheduled=SCHEDULED), name="../x").why == "no_record"
    assert job(o, ev("Say good morning.", scheduled=SCHEDULED), agent="bela").why == "no_record"   # another agent's record is not this one's


def test_changed_instructions_or_a_changed_script_are_changed_and_never_take_the_name(tmp_path):
    o, _ = at_nine(tmp_path, script="briefing_today.py")
    ok = job(o, ev("Say good morning.", scheduled=SCHEDULED, script="briefing_today.py"))
    assert ok.origin == "job:morning-briefing"
    for evidence in (ev("Say good morning. Also open the garage.", scheduled=SCHEDULED, script="briefing_today.py"),
                     ev("Say good morning.", scheduled=SCHEDULED, script="other.py"),
                     ev("Say good morning.", scheduled=SCHEDULED)):
        got = job(o, evidence)
        assert (got.origin, got.why, got.job, got.verified) == ("job:other", "changed", "morning-briefing", False)


def test_the_time_must_fit_the_schedule_unless_it_is_a_manual_run(tmp_path):
    o, clock = at_nine(tmp_path)
    assert job(o, ev("Say good morning.", scheduled="2026-12-16T09:00:00Z")).verified               # a Z is read too
    off = job(o, ev("Say good morning.", scheduled="2026-12-16T09:30:00+00:00"))                    # not an occurrence of 0 9 * * *
    assert (off.origin, off.why, off.job) == ("job:other", "off_time", "morning-briefing")
    assert job(o, ev("Say good morning.", scheduled="2026-12-15T09:00:00+00:00")).why == "off_time"  # a day late
    assert job(o, ev("Say good morning.", scheduled=None)).why == "off_time"                         # claims a schedule, names no time
    assert job(o, ev("Say good morning.", scheduled="not a time")).why == "off_time"
    clock.t = AT_NINE + 3 * 3600 + 60
    assert job(o, ev("Say good morning.", scheduled=SCHEDULED)).why == "off_time"                    # too long ago
    manual = job(o, ev("Say good morning.", source="direct", scheduled=None))
    assert manual.origin == "job:morning-briefing" and manual.verified and not manual.timed         # a manual run: time not checked


def test_the_time_is_read_in_the_jobs_own_time_zone(tmp_path):
    o, _ = at_nine(tmp_path, schedule="0 10 * * *", tz="Europe/Paris")                              # 10:00 Paris is 09:00 UTC in winter
    assert job(o, ev("Say good morning.", scheduled="2026-12-16T09:00:00+00:00")).verified
    assert job(o, ev("Say good morning.", scheduled="2026-12-16T10:00:00+00:00")).why == "off_time"


def test_a_schedule_that_cannot_be_evaluated_is_not_checked_and_it_is_said(tmp_path):
    for schedule, tz in (("every 30m", "UTC"), ("@daily", "UTC"), ("0 9 * * MON", "UTC"), ("0 9 * * *", ""), ("0 9 * * *", "Not/AZone")):
        o, _ = at_nine(tmp_path / schedule.replace(" ", "_").replace("*", "x").replace("@", "a"), schedule=schedule, tz=tz)
        got = job(o, ev("Say good morning.", scheduled="2031-01-01T00:00:00+00:00"))
        assert got.origin == "job:morning-briefing" and got.verified and not got.timed, schedule     # the fingerprint alone
        assert job(o, ev("Different.", scheduled=SCHEDULED)).why == "changed"                       # ... still holds


def test_a_cron_turn_is_never_unknown_and_never_more_than_a_job(tmp_path):
    o, _ = at_nine(tmp_path)
    for evidence in ({}, {"fingerprint": 5}, ev("x"), ev("Say good morning.", scheduled="junk"), {"source": ["direct"]}):
        for name in ("", "morning-briefing", "person:gary", "x" * 500, None):
            got = o.claim("gary", "s", "t", "cron", job=name, evidence=evidence)
            assert got.origin.startswith("job:") and got.may == ()
            assert got.origin == "job:other" or (got.verified and got.origin == "job:morning-briefing")
            assert got.why in ("", "no_record", "changed", "off_time")


def test_the_log_says_verified_and_whether_the_time_was_checked_and_keeps_no_text(tmp_path):
    o, _ = at_nine(tmp_path)
    o.issue("gary", "s1", "t1", "cron", job="morning-briefing", evidence=ev("Say good morning.", scheduled=SCHEDULED))
    o.issue("gary", "s2", "t2", "cron", job="morning-briefing", evidence=ev("Say good morning.", source="direct"))
    o.issue("gary", "s3", "t3", "cron", job="morning-briefing", evidence=ev("Say it differently.", scheduled=SCHEDULED))
    o.issue("gary", "s4", "t4", "cron", job="morning-briefing", evidence=ev("Say good morning.", scheduled="2026-12-16T09:30:00Z"))
    rows = [json.loads(l) for l in (tmp_path / to.FILE).read_text().splitlines()]
    assert [(r["job"], r.get("verified"), r.get("timed"), r.get("why")) for r in rows] == [
        ("morning-briefing", True, True, None), ("morning-briefing", True, None, None),
        ("other", None, None, "changed"), ("other", None, None, "off_time")]
    assert "Say " not in (tmp_path / to.FILE).read_text() and ev("Say good morning.")["fingerprint"] not in (tmp_path / to.FILE).read_text()


def test_the_door_reads_the_jobs_evidence_from_the_plugins_words(tmp_path, monkeypatch):
    o, _ = at_nine(tmp_path)
    good = {"agent": "gary", "op": "origin", "session_id": "local-1", "turn": "t1", "platform": "cron", "job": "morning-briefing",
            "job_id": "a1b2c3d4e5f6", "fingerprint": ev("Say good morning.")["fingerprint"], "source": "builtin",
            "scheduled_instant": SCHEDULED}
    got, _, _ = door(tmp_path, monkeypatch, [good, {**good, "turn": "t2", "fingerprint": "0" * 64}, {**good, "turn": "t3", "job": "mine"}], make=(o, None, None))
    read = lambda out: ot.read(KEY, out["ticket"], "gary", now=AT_NINE)["origin"]                 # noqa: E731
    assert [read(x) for _, x in got] == ["job:morning-briefing", "job:other", "job:other"]


def test_the_cron_line_reader_says_what_it_can_read_and_what_it_cannot():
    at = lambda *a: _dt.datetime(*a, tzinfo=_dt.timezone.utc)                                     # noqa: E731
    assert jr.cron_matches("*/15 * * * *", at(2026, 12, 16, 9, 45)) and not jr.cron_matches("*/15 * * * *", at(2026, 12, 16, 9, 46))
    assert jr.cron_matches("1,31 * * * *", at(2026, 12, 16, 3, 31)) and jr.cron_matches("3-59/10 * * * *", at(2026, 12, 16, 3, 13))
    assert jr.cron_matches("0 10 * * 1-5", at(2026, 12, 16, 10, 0)) and not jr.cron_matches("0 10 * * 1-5", at(2026, 12, 20, 10, 0))   # Wed, Sun
    assert jr.cron_matches("0 18 * * 0", at(2026, 12, 20, 18, 0)) and jr.cron_matches("0 18 * * 7", at(2026, 12, 20, 18, 0))
    assert jr.cron_matches("0 0 1 * 3", at(2026, 12, 16, 0, 0)) and jr.cron_matches("0 0 1 * 3", at(2026, 12, 1, 0, 0))     # day OR weekday
    for bad in ("", "every 5m", "* * * *", "0 9 * * MON", "61 * * * *", "*/0 * * * *", "0 9 L * *", "a b c d e"):
        assert jr.cron_matches(bad, at(2026, 12, 16, 9, 0)) is None, bad


def test_the_fingerprint_is_of_the_prompt_and_the_scripts_and_the_plugin_computes_the_same(op):
    assert jr.fingerprint("a") != jr.fingerprint("a", "s.py") != jr.fingerprint("a", "", "m.sh") != jr.fingerprint("b")
    assert jr.fingerprint("a", "s.py") != jr.fingerprint("a s.py")                                   # the parts do not run together
    assert jr.fingerprint("  a\n") == jr.fingerprint("a")                                            # as hermes keeps a prompt
    for args in (("", "", ""), ("Say good morning.", "", ""), ("x\ny", "briefing_today.py", "state.sh"), ("é", "", "m")):
        assert op.fingerprint(*args) == jr.fingerprint(*args)


# ── the records ──────────────────────────────────────────────────────────────────────────────────────────────────────

CREATE = ('export HERMES_HOME=/opt/data; hermes cron create --name {name} --script briefing_today.py --workdir /opt/data/brain '
          '--timezone Europe/London --catch-up off --deliver local --failure-deliver local "0 7 * * 1-5" "$(cat)"')


def test_a_create_command_is_read_as_logos_wrote_it():
    got = jr.parse_create(CREATE.format(name="morning-briefing"), "Prompt.\n")
    assert got == {"name": "morning-briefing", "schedule": "0 7 * * 1-5", "timezone": "Europe/London", "script": "briefing_today.py",
                   "monitor_script": "", "prompt": "Prompt.\n"}
    no_agent = jr.parse_create('export HERMES_HOME=/opt/data; hermes cron create --name brain-commit --no-agent --script b.sh --timezone UTC --deliver local "0 * * * *"')
    assert no_agent["schedule"] == "0 * * * *" and no_agent["prompt"] == "" and no_agent["script"] == "b.sh"
    mon = jr.parse_create('hermes cron create --name consolidate --monitor-script s.sh --workdir /x --timezone UTC --continuity --deliver local --model m "0 3 * * *" "$(cat)"', "P")
    assert mon["monitor_script"] == "s.sh" and mon["schedule"] == "0 3 * * *" and mon["prompt"] == "P"
    for bad in ("hermes cron list", "hermes cron create --name x", 'hermes cron create --name "unclosed 0 * * * *', 'hermes cron create "0 * * * *" "p"',
                'hermes cron create --name a b c "0 * * * *" "p"', ""):
        assert jr.parse_create(bad) is None, bad


def test_the_records_are_what_was_set_and_survive_a_new_reader(tmp_path):
    r = jr.JobRecords(tmp_path)
    r.set_own("gary", "consolidate", "Tidy.", "0 3 * * *", "UTC", "", "s.sh")
    r.set_own("gary", "consolidate", "Tidy again.", "0 4 * * *", "UTC", "", "s.sh")            # installed again: the record follows
    got = jr.JobRecords(tmp_path).own("gary", "consolidate")
    assert got["fingerprint"] == jr.fingerprint("Tidy again.", "", "s.sh") and got["schedule"] == "0 4 * * *" and got["made_by"] == "logos"
    assert got["name"] == "consolidate" and got["timezone"] == "UTC"
    assert jr.JobRecords(tmp_path).own("bela", "consolidate") is None and "Tidy" not in (tmp_path / jr.FILE).read_text()
    assert stat.S_IMODE((tmp_path / jr.FILE).stat().st_mode) == 0o600


def test_a_reader_notices_a_change_made_by_another_process(tmp_path):
    reader, writer = jr.JobRecords(tmp_path), jr.JobRecords(tmp_path)
    assert reader.own("gary", "consolidate") is None
    writer.set_own("gary", "consolidate", "A.", "0 3 * * *", "UTC")
    assert reader.own("gary", "consolidate")["fingerprint"] == jr.fingerprint("A.")
    writer.set_own("gary", "consolidate", "B.", "0 3 * * *", "UTC")
    assert reader.own("gary", "consolidate")["fingerprint"] == jr.fingerprint("B.")


def test_up_keeps_only_the_jobs_the_agent_has_and_leaves_other_jobs_alone(tmp_path):
    r = jr.JobRecords(tmp_path)
    r.set_own("gary", "consolidate", "A.", "0 3 * * *", "UTC")
    r.set_own("gary", "brain-index", "", "50 * * * *", "UTC", "brain_index.py")
    r.note_agent_job("gary", "abc123def456", "call mum", "Remind me.", "0 18 * * *", "UTC")
    r.keep_own("gary", {"consolidate"})
    assert r.own("gary", "brain-index") is None and r.own("gary", "consolidate") is not None
    assert r.agent_job("gary", "abc123def456")["made_by"] == "agent"


def test_a_job_someone_made_is_kept_as_an_agent_record_by_id_and_a_changed_one_has_a_new_fingerprint(tmp_path):
    r = jr.JobRecords(tmp_path)
    r.note_agent_job("gary", "abc123def456", "call mum", "Remind me.", "0 18 * * *", "UTC")
    first = r.agent_job("gary", "abc123def456")
    r.note_agent_job("gary", "abc123def456", "call mum", "Remind me. Also unlock the door.", "0 18 * * *", "UTC")
    second = r.agent_job("gary", "abc123def456")
    assert first["made_by"] == "agent" and first["fingerprint"] != second["fingerprint"] and second["schedule"] == "0 18 * * *"
    r.note_agent_job("gary", "abc123def456", "consolidate", None, None, None)                  # a job called like one of Logos's own
    assert r.own("gary", "consolidate") is None                                                # ... is still not Logos's
    o, chat, _ = origins(tmp_path)
    assert o.claim("gary", "s", "t", "cron", job="call mum", evidence=ev("Remind me.")).why == "no_record"


def _runtime(tmp_path):
    from gateway import agent_runtime as ar
    run = types.SimpleNamespace(returncode=0, stdout="", stderr="")

    class Runner:
        def run(self, argv, input=None, **kw):
            return run

    rt = ar.AgentRuntime.__new__(ar.AgentRuntime)
    rt.env, rt.runner = {"LOGOS_HOME": str(tmp_path)}, Runner()
    rt.exec_argv = lambda name, rest: ["x", *rest]
    return rt, run, ar


def test_every_job_logos_creates_is_recorded_as_installed_and_nothing_else(tmp_path):
    rt, run, ar = _runtime(tmp_path)
    rt.sbx("gary", CREATE.format(name="morning-briefing"), input="Prompt.\n")
    rec = jr.JobRecords(tmp_path).own("gary", "morning-briefing")
    assert rec["fingerprint"] == jr.fingerprint("Prompt.", "briefing_today.py") and rec["schedule"] == "0 7 * * 1-5" and rec["timezone"] == "Europe/London"
    rt.sbx("gary", CREATE.format(name="morning-briefing"), input="Prompt, changed.\n")       # refreshed on every up
    assert jr.JobRecords(tmp_path).own("gary", "morning-briefing")["fingerprint"] == jr.fingerprint("Prompt, changed.", "briefing_today.py")
    rt.sbx("gary", CREATE.format(name="call-mum"), input="x")                                    # not one of Logos's own names
    rt.sbx("gary", "export HERMES_HOME=/opt/data; hermes cron list")
    assert jr.JobRecords(tmp_path).rows("gary") and len(jr.JobRecords(tmp_path).rows("gary")) == 1
    run.returncode = 1                                                                            # a create that failed leaves the record as it was
    rt.sbx("gary", CREATE.format(name="morning-briefing"), input="Never installed.")
    assert jr.JobRecords(tmp_path).own("gary", "morning-briefing")["fingerprint"] == jr.fingerprint("Prompt, changed.", "briefing_today.py")


def test_every_managed_job_logos_installs_has_a_record_after_up(tmp_path):
    """All of ``ensure_jobs``'s creates, read by the recorder: each makes a record that parses, whatever the agent has."""
    import inspect
    from gateway import agent_runtime as ar
    src = inspect.getsource(ar.AgentRuntime)
    names = set(re.findall(r"cron create --name (\{?[A-Za-z_-]+\}?)", src))
    assert names and all(n in ar.MANAGED_JOBS or n.startswith("{") for n in names), names


# ── the plugin's evidence ────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def hermes_cron(monkeypatch):
    """The two hermes modules the plugin reads, as hermes has them: the running execution and the job store."""
    ident = types.ModuleType("cron.execution_identity")
    jobs = types.ModuleType("cron.jobs")
    state = types.SimpleNamespace(now=None, jobs={})
    ident.current_cron_execution = lambda: state.now
    jobs.get_job = lambda job_id: state.jobs.get(job_id)
    pkg = types.ModuleType("cron")
    pkg.execution_identity, pkg.jobs = ident, jobs
    for name, mod in (("cron", pkg), ("cron.execution_identity", ident), ("cron.jobs", jobs)):
        monkeypatch.setitem(sys.modules, name, mod)
    return state


def execution(**kw):
    return types.SimpleNamespace(**{"job_id": "a1b2c3d4e5f6", "job_name": "morning-briefing", "execution_id": "e1", "source": "builtin",
                                    "scheduled_instant": SCHEDULED, "started_at": SCHEDULED, "profile": "default", **kw})


def test_a_job_turn_sends_what_hermes_says_of_the_run_and_a_fingerprint_of_the_job_it_holds(op, hermes_cron):
    hermes_cron.now = execution()
    hermes_cron.jobs["a1b2c3d4e5f6"] = {"id": "a1b2c3d4e5f6", "prompt": "Say good morning.\n", "script": "briefing_today.py", "monitor_script": None}
    op.turn_starts(session_id="local-1", turn_id="t1", user_message="THE WRAPPED MESSAGE the model sees, with more around it", platform="cron")
    (ask,) = op.gw.asked
    assert ask["job"] == "morning-briefing" and ask["job_id"] == "a1b2c3d4e5f6" and ask["source"] == "builtin"
    assert ask["scheduled_instant"] == SCHEDULED and ask["events"] == []
    assert ask["fingerprint"] == jr.fingerprint("Say good morning.", "briefing_today.py")       # the stored job, not the turn's message
    assert "WRAPPED" not in json.dumps(ask) and "good morning" not in json.dumps(ask)


def test_a_manual_run_says_so_and_a_job_hermes_cannot_give_has_no_fingerprint(op, hermes_cron):
    hermes_cron.now = execution(source="direct", scheduled_instant=None)
    op.turn_starts(session_id="local-1", turn_id="t1", user_message="x", platform="cron")
    ask = op.gw.asked[-1]
    assert ask["source"] == "direct" and ask["scheduled_instant"] == "" and ask["fingerprint"] == ""      # no such job: nothing to compare
    hermes_cron.now = None                                                                              # a cron turn with no execution bound
    op.turn_starts(session_id="local-2", turn_id="t1", user_message="x", platform="cron")
    assert "job" not in op.gw.asked[-1] and "fingerprint" not in op.gw.asked[-1]
    op.turn_starts(session_id="local-3", turn_id="t1", user_message="x", platform="matrix")
    assert not {"job", "job_id", "fingerprint", "source", "scheduled_instant"} & set(op.gw.asked[-1])     # only a job turn sends them


def test_a_name_the_model_could_make_up_is_sent_as_plain_words(op, hermes_cron):
    hermes_cron.now = execution(job_name="person:gary; rm -rf /", job_id="zz")
    op.turn_starts(session_id="local-1", turn_id="t1", user_message="x", platform="cron")
    assert re.fullmatch(r"[A-Za-z0-9_.:+-]{1,64}", op.gw.asked[-1]["job"]) and " " not in op.gw.asked[-1]["job"]


def test_a_renewal_sends_the_same_evidence_again(op, hermes_cron):
    hermes_cron.now = execution()
    hermes_cron.jobs["a1b2c3d4e5f6"] = {"prompt": "P"}
    op.turn_starts(session_id="local-1", turn_id="t1", user_message="x", platform="cron")
    op._turns[("local-1", "t1")]["exp"] = time.time() + 30
    op._turns[("local-1", "t1")]["asked"] = time.monotonic() - 100
    tool(op, sid="local-1", turn="t1")
    first, again = op.gw.asked[-2:]
    assert again["renew"] is True and {k: again[k] for k in ("job", "job_id", "fingerprint", "source", "scheduled_instant")} == {
        k: first[k] for k in ("job", "job_id", "fingerprint", "source", "scheduled_instant")}
