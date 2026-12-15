"""gateway/skills_share_offers.py (16 Dec): Logos suggests sharing a skill an agent keeps using. Made-up names only."""
from __future__ import annotations

import asyncio
import os
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import notify_prefs, notify_watch, skills_library as sl, skills_share_offers as so

NOW = 1_000_000.0


def row(name, loads=3, library_id=""):
    return {"name": name, "description": "", "category": "", "files": 0, "made": 1, "changed": 0, "used": 0,
            "loads": loads, "library_id": library_id}


GARY = {"owners": ["gary"], "display_name": "Gary's agent"}


# ── the rule ───────────────────────────────────────────────────────────────────────────────────

def test_the_threshold_is_one_named_constant():
    assert so.THRESHOLD == 3
    assert so.rule([row("a", so.THRESHOLD - 1), row("b", so.THRESHOLD)]) == [{"name": "b", "loads": so.THRESHOLD}]


def test_a_skill_from_the_library_is_not_offered():
    assert so.rule([row("bin-day", 9, library_id="bin-day-1a2b3c"), row("plant-care", 9)]) == [{"name": "plant-care", "loads": 9}]


def test_an_agent_that_does_not_use_the_library_offers_nothing():
    rows = [row("bin-day", 9)]
    assert so.offers_for(GARY, rows) == [{"name": "bin-day", "loads": 9}]
    assert so.offers_for({**GARY, "skills_library": False}, rows) == []
    assert so.offers_for({**GARY, "sandbox": False}, rows) == []
    assert so.offers_for({"display_name": "No one's"}, rows) == []          # belongs to nobody
    assert so.offers_for({"owners": []}, rows) == []
    assert so.offers_for(GARY, None) == []


# ── what is kept ───────────────────────────────────────────────────────────────────────────────

def test_a_dismissal_is_owner_only_keeps_four_things_and_is_for_good(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    assert so.path(env) == tmp_path / "logos" / "skills-share-offers.json"
    store = so.Dismissed(so.path(env))
    assert store.dismiss("gary", "bin-day", "gary", now=50)
    assert not store.dismiss("gary", "bin-day", "bela", now=60)              # once
    assert oct(os.stat(store.file).st_mode & 0o777) == "0o600"
    assert store._load() == [{"agent": "gary", "skill": "bin-day", "by": "gary", "at": 50}]
    assert so.Dismissed(store.file).keys() == {("gary", "bin-day")}          # a new start keeps it


# ── the feed ───────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def world(tmp_path, monkeypatch):
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    app = {"skills_library": sl.Library(sl.path(env))}
    calls = []

    def boom(*a, **k):
        calls.append(a)
        raise AssertionError("a helper was started")
    monkeypatch.setattr(sl, "skills_of", boom)
    return app, env, calls


def visible(*names):
    defs = {"gary": GARY, "bela": {"owners": ["bela"], "display_name": "Bela's agent"},
            "juno": {"owners": ["gary", "bela"], "role": "household", "display_name": "Juno"}}
    return {n: {"owners": defs[n]["owners"], "definition": defs[n]} for n in names}


def seed(app, agent, **skills):
    so.cache(app)[agent] = {"at": NOW, "skills": {n: {"loads": c, "since": NOW - 60} for n, c in skills.items()}}


def test_the_feed_item_has_the_kind_id_text_and_both_actions(world):
    app, env, calls = world
    seed(app, "gary", **{"bin-day": 5})
    [i] = so.notifications_for(app, visible("gary"), env)
    assert i["id"] == "skillshare:gary:bin-day" and i["kind"] == "skill_share" and i["type"] == "update"
    assert i["title"] == "Gary's agent has used its skill “bin-day” 5 times"
    assert i["go"] == "Share with the household" and i["link"] == "#/skills/gary~bin-day?share=1"
    assert i["dismiss"] == {"agent": "gary", "name": "bin-day"} and i["ts"] == NOW - 60
    assert calls == []                                                       # the feed never started a helper


def test_it_goes_once_shared_or_dismissed_and_never_comes_back(world):
    app, env, _ = world
    seed(app, "gary", **{"bin-day": 5, "plant-care": 4, "piano": 3})
    app["skills_library"].share(agent="gary", skill="bin-day", text="---\nname: bin-day\ndescription: x\n---\nb\n", by="gary")
    so._dismissed(app, env).dismiss("gary", "plant-care", "gary")
    assert [i["id"] for i in so.notifications_for(app, visible("gary"), env)] == ["skillshare:gary:piano"]
    app["skills_library"].unshare(app["skills_library"].find("gary", "bin-day"))     # unshared later: offered again
    assert {i["id"] for i in so.notifications_for(app, visible("gary"), env)} == {"skillshare:gary:bin-day", "skillshare:gary:piano"}


def test_a_skill_the_store_added_does_not_count_as_this_agents_share(world):
    app, env, _ = world
    seed(app, "gary", **{"bin-day": 5})
    app["skills_library"]._save({"s-1": {"name": "bin-day", "from_agent": "gary", "skill": "bin-day", "store": "x",
                                         "versions": [{"v": 1, "text": "t", "by": "bela", "at": 1}], "shared_by": "bela"}})
    assert len(so.notifications_for(app, visible("gary"), env)) == 1


def test_only_the_people_who_may_share_it_see_it(world):
    app, env, _ = world
    seed(app, "gary", **{"bin-day": 5})
    seed(app, "juno", **{"rota": 3})
    mine = {i["id"] for i in so.notifications_for(app, visible("gary", "juno"), env)}
    assert mine == {"skillshare:gary:bin-day", "skillshare:juno:rota"}
    # Bela: the household agent's, not Gary's. An admin who can only see names has no agent of theirs listed: nothing.
    assert {i["id"] for i in so.notifications_for(app, visible("bela", "juno"), env)} == {"skillshare:juno:rota"}
    assert so.notifications_for(app, {}, env) == []


def test_an_agent_not_looked_at_yet_offers_nothing_and_does_not_wait(world):
    app, env, calls = world
    assert so.notifications_for(app, visible("gary"), env) == [] and calls == []


# ── the background look ────────────────────────────────────────────────────────────────────────

def test_looking_keeps_since_and_a_failed_read_keeps_what_was_known(monkeypatch, tmp_path):
    app = {so.STORE_KEY: so.Dismissed(tmp_path / so.FILE)}
    reads = []
    monkeypatch.setattr(sl, "skills_of", lambda rt, n, now=0.0, fresh=False: reads.append(n) or [row("bin-day", 4), row("one-off", 1)])
    so.refresh_agent(app, object(), "gary", GARY, NOW)
    assert so.cache(app)["gary"] == {"at": NOW, "skills": {"bin-day": {"loads": 4, "since": NOW}}}
    monkeypatch.setattr(sl, "skills_of", lambda rt, n, now=0.0, fresh=False: [row("bin-day", 6)])
    so.refresh_agent(app, object(), "gary", GARY, NOW + 3600)
    assert so.cache(app)["gary"]["skills"]["bin-day"] == {"loads": 6, "since": NOW}      # same offer, not new again
    monkeypatch.setattr(sl, "skills_of", lambda rt, n, now=0.0, fresh=False: None)
    so.refresh_agent(app, object(), "gary", GARY, NOW + 7200)
    assert so.cache(app)["gary"]["skills"]["bin-day"]["loads"] == 6
    monkeypatch.setattr(sl, "skills_of", lambda rt, n, now=0.0, fresh=False: (_ for _ in ()).throw(RuntimeError("docker")))
    so.refresh_agent(app, object(), "gary", GARY, NOW + 9000)                          # raises nothing
    assert so.cache(app)["gary"]["skills"]["bin-day"]["loads"] == 6


def test_an_offer_is_not_new_again_after_the_dashboard_restarts(monkeypatch, tmp_path):
    monkeypatch.setattr(sl, "skills_of", lambda rt, n, now=0.0, fresh=False: [row("bin-day", 4)])
    app = {so.STORE_KEY: so.Dismissed(tmp_path / so.FILE)}
    so.refresh_agent(app, object(), "gary", GARY, NOW)
    again = {so.STORE_KEY: so.Dismissed(tmp_path / so.FILE)}                           # a new process: nothing in memory
    so.refresh_agent(again, object(), "gary", GARY, NOW + 86400)
    assert so.cache(again)["gary"]["skills"]["bin-day"]["since"] == NOW
    assert oct((tmp_path / so.FILE).stat().st_mode & 0o777) == "0o600"
    again[so.STORE_KEY].dismiss("gary", "bin-day", "gary", NOW)                        # Not now keeps the times, and the reverse
    assert again[so.STORE_KEY].since("gary", ["bin-day"], NOW + 5) == {"bin-day": NOW}
    assert again[so.STORE_KEY].keys() == {("gary", "bin-day")}
    monkeypatch.setattr(sl, "skills_of", lambda rt, n, now=0.0, fresh=False: [])       # no longer offered: forgotten
    so.refresh_agent(again, object(), "gary", GARY, NOW + 90000)
    assert again[so.STORE_KEY]._offered() == {}


def test_each_agent_is_looked_at_about_every_half_hour_and_one_failure_spares_the_rest(monkeypatch, tmp_path):
    defs = {"gary": GARY, "bela": {"owners": ["bela"]}, "juno": {"owners": ["gary", "bela"], "role": "household"}}
    rt = types.SimpleNamespace(defined=lambda: list(defs), load=lambda n: defs[n], env={})
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: rt)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda r, db: {n: a["owners"] for n, a in defs.items()})
    reads = []

    def read(runtime, n, now=0.0, fresh=False):
        reads.append(n)
        if n == "bela":
            raise RuntimeError("docker")
        return [row("bin-day", 5)]
    monkeypatch.setattr(sl, "skills_of", read)
    app = {"sandbox_backend": object(), so.STORE_KEY: so.Dismissed(tmp_path / so.FILE)}
    assert so.refresh(app, NOW) == 3 and sorted(reads) == ["bela", "gary", "juno"]
    assert set(so.cache(app)) == {"gary", "juno"}
    reads.clear()
    assert so.refresh(app, NOW + 60) == 1 and reads == ["bela"]                        # the failed one tries again; the others wait
    reads.clear()
    assert so.refresh(app, NOW + so.REFRESH_SECONDS + 1) == 3
    assert so.REFRESH_SECONDS == 1800


def test_the_feed_code_never_reads_skills_itself():
    import inspect
    src = inspect.getsource(so.notifications_for)
    assert "skills_of" not in src and "_run" not in src and "to_thread" not in src


# ── Not now ────────────────────────────────────────────────────────────────────────────────────

class Db:
    def __init__(self):
        self.audit = []

    def get_user_by_username(self, name):
        return {"username": name}

    def write_audit_log(self, *a, **k):
        self.audit.append((a, k))


def test_not_now_is_kept_audited_and_only_for_who_may_share_it(tmp_path, monkeypatch):
    db = Db()
    monkeypatch.setattr(d, "auth_db", db)
    defs = {"gary": GARY, "bela": {"owners": ["bela"], "display_name": "Bela's agent"}}
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    rt = types.SimpleNamespace(defined=lambda: list(defs), load=lambda n: defs[n], env=env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: rt)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda r, db_: {n: a["owners"] for n, a in defs.items()})
    who = {"u": {"id": "u1", "username": "gary", "role": "admin"}}
    monkeypatch.setattr(d, "_user", lambda request: who["u"])

    async def go():
        app = web.Application()
        sl.register(app)
        out = []
        async with TestClient(TestServer(app)) as c:
            h = {"X-CSRF-Token": "t", "Cookie": "csrf_token=t"}
            for user, agent in (("gary", "bela"), ("gary", "gary"), ("gary", "gary")):       # an admin cannot for Bela's agent
                who["u"] = {"id": user, "username": user, "role": "admin"}
                r = await c.post("/api/v2/skills/share-offers/dismiss", json={"agent": agent, "name": "bin-day"}, headers=h)
                out.append(r.status)
            r = await c.post("/api/v2/skills/share-offers/dismiss", json={"agent": "gary"}, headers=h)
            out.append(r.status)
        return out, app
    out, app = asyncio.run(go())
    assert out == [404, 200, 200, 400]
    assert so.Dismissed(so.path(env)).keys() == {("gary", "bin-day")}
    assert [a[0][1] for a in db.audit] == ["skill_share_offer_dismissed"]                 # audited once
    assert db.audit[0][1]["metadata"] == {"agent": "gary", "skill": "bin-day"}
    # Gone for everyone: the next feed leaves it out.
    seed(app, "gary", **{"bin-day": 5})
    assert so.notifications_for(app, visible("gary"), env) == []


# ── muting and phone alerts ────────────────────────────────────────────────────────────────────

def test_it_can_be_turned_off_and_never_reaches_a_phone():
    g = notify_prefs.GROUP["skill_share"]
    assert g["name"] == "Skills worth sharing" and g["levels"] == notify_prefs.SHOWN
    assert notify_prefs.FEED_KIND["skill_share"] == "skill_share"
    item = {"id": "skillshare:gary:bin-day", "kind": "skill_share", "type": "update"}
    off = {"notify_levels": {"skill_share": notify_prefs.OFF}}
    assert notify_prefs.filter_items([item], {}) == [item]
    assert notify_prefs.filter_items([item], off) == []
    assert "skill_share" in notify_prefs.hidden_groups(off)
    assert notify_watch.watched(item) is None and "skill_share" not in notify_watch.WATCHED
    shown = {x["id"] for x in notify_prefs.settings_for({}, False)["groups"]}
    assert "skill_share" in shown
