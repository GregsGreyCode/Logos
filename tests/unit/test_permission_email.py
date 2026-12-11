"""Settings › Permissions, stage 2, area 5 (4 Dec): Email, the rest. Reading can be turned off for an agent (every
email tool refused; its drafts and its calendar events from email go with it), and "Calendar events from email" on its own (the
job still fires, the mail service gives it no email). Both are the mail service's refusals, from its config
(gateway/mail_host.service_config); with no table that config is byte for byte what it was."""
import asyncio
import json
import types
from datetime import datetime, timedelta, timezone

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import mail_host as mh, permission_table as pt, permissions as p
from tests.unit.test_mail_drafts import G, ms, svc  # noqa: F401  (the fixture: alex and robin, a mailbox each)
from tests.unit.test_mail_service import row

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "noticeboard": True,
        "calendar": {"enabled": True, "person": "alex"}, "mail": {"enabled": True, "person": "alex", "calendar": True},
        "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"], "noticeboard": True,
         "calendar": {"enabled": True, "person": "robin"}, "mail": {"enabled": True, "person": "robin"},
         "model": {"provider": "lmstudio", "default": "m"}}
SAM = {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household",
             "owners": ["alex", "robin", "sam"], "noticeboard": True, "calendar": {"enabled": True},
             "mail": {"enabled": True, "person": "alex"},        # a hand-made mistake: it never reads email all the same
             "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "sam": SAM, "household": HOUSEHOLD}
TOKENS = {"alex": "ta", "robin": "tr"}
BOXES = {"aaaa0001": {"kind": "gmail", "address": "alex@example.com", "person": "alex", "id": "aaaa0001"}}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


def dump(cfg):
    return json.dumps(cfg, indent=1, sort_keys=True, ensure_ascii=False)


# ── the table -> the mail service's config ──────────────────────────────────────────────────────────────────────

def test_no_table_is_the_config_byte_for_byte(env):
    using = {n: a for n, a in AGENTS.items() if mh.uses_mail(a)}
    assert sorted(using) == ["alex", "robin"]                                    # never the household agent
    before = dump({"agents": {n: {"token": TOKENS[n], "person": n, "role": "person"} for n in using},
                   "mailboxes": BOXES})
    assert dump(mh.service_config(using, TOKENS, BOXES)) == before
    assert dump(mh.service_config(using, TOKENS, BOXES, mh.draft_levels(env))) == before          # no file at all
    # Cells of other areas, and cells at their own level, change nothing either.
    other = {"alex": {"calendar.own_write": "none", "lists.household": "read", "email.read": "read",
                      "calendar.from_email": "suggest", "email.draft": "tell"}}
    assert dump(mh.service_config(using, TOKENS, BOXES, other)) == before


def test_the_levels_go_into_the_agents_entry(env):
    using = {n: a for n, a in AGENTS.items() if mh.uses_mail(a)}
    cfg = mh.service_config(using, TOKENS, BOXES, {"alex": {"email.read": "none"}, "robin": {"calendar.from_email": "none"}})
    assert cfg["agents"]["alex"] == {"token": "ta", "person": "alex", "role": "person",
                                     "read": "none", "drafts": "none", "calendar": "none"}      # all three go together
    assert cfg["agents"]["robin"] == {"token": "tr", "person": "robin", "role": "person", "calendar": "none"}
    cfg = mh.service_config(using, TOKENS, BOXES, {"alex": {"calendar.from_email": "none", "email.draft": "suggest"}})
    assert cfg["agents"]["alex"] == {"token": "ta", "person": "alex", "role": "person", "drafts": "suggest", "calendar": "none"}
    # From the household's file, as MailHost.up reads it.
    pt.save(env, "household", {"agents": {"alex": {"email.read": "none"}}})
    assert mh.service_config(using, TOKENS, BOXES, mh.draft_levels(env))["agents"]["alex"]["read"] == "none"


def test_the_calendar_service_is_not_given_the_email_cell(env):
    # "Calendar events from email" sits in the Calendar area of the grid, but the mail service holds it.
    pt.save(env, "household", {"agents": {"alex": {"calendar.from_email": "none"}}})
    assert pt.calendar_levels(env) == {}
    pt.save(env, "household", {"agents": {"alex": {"calendar.from_email": "none", "calendar.own_write": "suggest"}}})
    assert pt.calendar_levels(env) == {"alex": {"calendar.own_write": "suggest"}}


# ── the mail service refuses ────────────────────────────────────────────────────────────────────────────────────

def call(s, agent, name, **args):
    r = ms.handle_rpc(s, agent, {"id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]
    return r["isError"], r["content"][0]["text"]


def test_reading_turned_off_refuses_every_tool_and_names_settings(svc):  # noqa: F811
    svc.agents["alex"]["read"] = "none"
    for name, args in (("mail_new", {}), ("mail_needs_reply", {}), ("mail_no_reply", {"id": f"{G}:o:2"}), ("mail_search", {"query": "notice"}),
                       ("mail_read", {"id": f"{G}:o:2"}), ("mail_thread", {"id": f"{G}:o:2"}),
                       ("mail_for_calendar", {"peek": True}), ("mail_for_calendar", {}), ("mail_calendar_done", {"ids": []}),
                       ("mail_save_draft", {"id": f"{G}:o:2", "body": "Yes."})):
        err, text = call(svc, "alex", name, **args)
        assert err and "Settings › Permissions" in text and "Giving notice" not in text, name
    assert svc.http.calls == []                                             # nothing reached the mailbox
    assert sorted(ms.TOOL_NAMES) == sorted(["mail_new", "mail_needs_reply", "mail_no_reply", "mail_search", "mail_read", "mail_thread",
                                            "mail_for_calendar", "mail_calendar_done", "mail_save_draft"])   # all covered
    err, text = call(svc, "robin", "mail_new")                              # the other agent: as ever
    assert not err
    del svc.agents["alex"]["read"]
    assert not call(svc, "alex", "mail_new")[0]                             # and back, with nothing kept against it


def clock(monkeypatch, start):
    t = {"now": start}
    monkeypatch.setattr(ms, "now", lambda: t["now"])
    return t


def at(when, id, **kw):
    return {**row(id, **kw), "date": ms.iso(when), "person": "alex", "box": G}


def test_dates_from_email_off_gives_the_job_nothing_and_no_looking_back(svc, monkeypatch):  # noqa: F811
    t0 = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)      # after everything the fixture holds
    t = clock(monkeypatch, t0)
    assert svc.mail_for_calendar("alex", peek=True) == {"waiting": 0, "newest": ""}        # switched on now
    svc.store.put([at(t0 + timedelta(minutes=5), "o:30", subject="Check-up Tue 10:30")])
    assert svc.mail_for_calendar("alex", peek=True)["waiting"] == 1
    # Turned off in Settings › Permissions: the job's peek finds nothing (and is not an error: no model call follows),
    # the full call gives no email and says why, and the rest of its email is as ever.
    svc.agents["alex"]["calendar"] = "none"
    t["now"] = t0 + timedelta(minutes=15)
    peek = svc.mail_for_calendar("alex", peek=True)
    assert peek["waiting"] == 0 and peek["newest"] == "" and "Settings › Permissions" in peek["off"]
    err, text = call(svc, "alex", "mail_for_calendar")
    out = json.loads(text)
    assert not err and out["emails"] == [] and out["more_waiting"] == 0 and "Settings › Permissions" in out["note"]
    assert svc.mail_calendar_done("alex", [f"{G}:o:30"])["done"] == 0
    assert not call(svc, "alex", "mail_new")[0] and not call(svc, "alex", "mail_thread", id=f"{G}:o:2")[0]
    # Email that comes while it is off...
    svc.store.put([at(t0 + timedelta(minutes=20), "o:31", subject="Party Sat 19:00")])
    t["now"] = t0 + timedelta(minutes=30)
    assert svc.mail_for_calendar("alex", peek=True)["waiting"] == 0                        # (the job asks again)
    # ...is never looked at once it is on again; what comes after is.
    del svc.agents["alex"]["calendar"]
    t["now"] = t0 + timedelta(minutes=45)
    assert svc.mail_for_calendar("alex", peek=True) == {"waiting": 0, "newest": ""}
    svc.store.put([at(t0 + timedelta(minutes=50), "o:32", subject="Dinner Fri 20:00")])
    assert svc.mail_for_calendar("alex", peek=True) == {"waiting": 1, "newest": f"{G}:o:32"}


def test_off_at_a_restart_moves_the_marker_too(svc, monkeypatch):  # noqa: F811
    t0 = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)      # after everything the fixture holds
    t = clock(monkeypatch, t0)
    svc.mail_for_calendar("alex", peek=True)                                               # on now
    robin_since = svc.store.meta("person:robin", "calendar_since")
    t["now"] = t0 + timedelta(hours=2)
    agents = {**svc.agents, "alex": {**svc.agents["alex"], "read": "none"}}                # reading off: dates go with it
    again = ms.Service(svc.store, agents, dict(svc.mailboxes), log=lambda m: None)         # the restart of a change
    assert again.calendar_off("alex") and not again.calendar_off("robin")
    assert again.store.meta("person:alex", "calendar_since") == ms.iso(t0 + timedelta(hours=2))
    assert again.store.meta("person:robin", "calendar_since") == robin_since               # nobody else's
    # One that never had it on has no marker made for it.
    assert robin_since == ""


# ── the grid: what may be lowered, and what goes with what ──────────────────────────────────────────────────────

def test_the_cells_offer_only_off_and_say_what_holds_them(env):
    g = cells(p.derive(AGENTS, sorted(AGENTS), env))
    ed = lambda ab, a: g[ab][a].get("edit") or {}
    assert ed("email.read", "alex")["options"] == ["none", "read"] and ed("email.read", "robin")["options"] == ["none", "read"]
    assert ed("calendar.from_email", "alex")["options"] == ["none", "suggest"]
    applies = ed("calendar.from_email", "alex")["applies"]
    # One story (5 Dec): the agent keeps running, and its email-to-calendar routine stops at once (no "keeps running").
    assert "mail service" in applies and "the agent keeps running" in applies and "stops at once" in applies
    assert "finds nothing" not in applies and "job keeps running" not in applies
    assert "mail service" in ed("email.read", "alex")["applies"]
    # Robin's job is off in Settings › Email (the lower of the two wins: nothing here can turn it on).
    assert g["calendar.from_email"]["robin"]["level"] == "none" and "options" not in ed("calendar.from_email", "robin")
    # No email at all, and the household agent (never, whatever its definition says): nothing to lower.
    assert "options" not in ed("email.read", "sam") and "options" not in ed("calendar.from_email", "sam")
    assert g["email.read"]["household"]["locked"] and "options" not in ed("email.read", "household")
    assert "calendar.from_email" not in p.NOT_YET and "edit" not in g["email.send"]["alex"]
    # Lowered: each cell says so, checked by the mail service, and the two that need reading go with it.
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels={"alex": {"email.read": "none"}}))
    for ab in ("email.read", "email.draft", "calendar.from_email"):
        c = g[ab]["alex"]
        assert c["level"] == "none" and c["strength"] == "checked" and "mail service" in c["enforced"], ab
    assert ed("email.read", "alex")["default"] == "read" and g["email.read"]["robin"]["level"] == "read"
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels={"alex": {"calendar.from_email": "none"}}))
    c = g["calendar.from_email"]["alex"]
    assert c["level"] == "none" and c["strength"] == "checked" and "job is stopped" in c["allows"] and c["note"] == "turned off here"
    assert g["email.read"]["alex"]["level"] == "read" and g["email.draft"]["alex"]["level"] == "suggest"


@pytest.fixture
def put(monkeypatch, env):
    runtime = types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: None)
    monkeypatch.setattr(d, "_user", lambda request: who["user"])
    who, applied = {}, []

    def run(body, role="admin"):
        who["user"] = {"id": "u", "username": "robin", "display_name": "Robin", "role": role}

        async def go():
            app = web.Application()
            app["permissions_apply"] = lambda rt: applied.append(1) or "applied"
            p.register(app)
            async with TestClient(TestServer(app)) as c:
                c.session.cookie_jar.update_cookies({"csrf_token": "x"})
                r = await c.put("/api/v2/permissions", json=body, headers={"X-CSRF-Token": "x"})
                return r.status, await r.json()
        return asyncio.run(go())
    run.applied = applied
    return run


def test_put_reading_off_takes_drafts_and_dates_with_it_and_undo_is_one_change(put, env):
    s, out = put({"agent": "alex", "cell": "email.read", "level": "none"})
    assert s == 200 and put.applied == [1]
    assert pt.load(env, "household")["agents"] == {"alex": {"email.read": "none", "email.draft": "none",
                                                            "calendar.from_email": "none"}}
    assert sorted((e["cell"], e["from"], e["to"]) for e in out["done"]) == [
        ("calendar.from_email", "suggest", "none"), ("email.draft", "suggest", "none"), ("email.read", "read", "none")]
    assert all(cells(out)[c]["alex"]["level"] == "none" for c in ("email.read", "email.draft", "calendar.from_email"))
    # Undo: the levels before, as one change.
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {}
    assert cells(out)["email.read"]["alex"]["level"] == "read" and cells(out)["calendar.from_email"]["alex"]["level"] == "suggest"


def test_put_dates_off_alone_and_raising_it_brings_reading_back(put, env):
    s, out = put({"agent": "alex", "cell": "calendar.from_email", "level": "none"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"calendar.from_email": "none"}}   # nothing goes with it
    assert cells(out)["email.read"]["alex"]["level"] == "read"
    put({"agent": "alex", "cell": "email.read", "level": "none"})
    s, out = put({"agent": "alex", "cell": "calendar.from_email", "level": "suggest"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"email.draft": "none"}}           # reading is back
    assert cells(out)["email.read"]["alex"]["level"] == "read" and cells(out)["calendar.from_email"]["alex"]["level"] == "suggest"


def test_put_refuses_more_than_the_definition_and_anyone_but_the_admin(put, env):
    s, out = put({"agent": "robin", "cell": "calendar.from_email", "level": "suggest"})    # off in Settings › Email
    assert s == 400 and pt.load(env, "household")["agents"] == {}
    s, out = put({"agent": "household", "cell": "email.read", "level": "read"})           # never the household agent
    assert s == 400
    s, out = put({"agent": "alex", "cell": "email.read", "level": "tell"})                # not a level of this cell
    assert s == 400
    s, out = put({"agent": "alex", "cell": "email.read", "level": "none"}, role="user")
    assert s == 403 and pt.load(env, "household")["agents"] == {} and put.applied == []
