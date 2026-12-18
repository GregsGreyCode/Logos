"""Settings › Permissions (stage 1): the grid is derived from the rules in force, and agrees with what each service is
configured with (gateway/permissions.py)."""

import asyncio
import json
import threading
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import calendar_host, house_host, house_service, mail_host, permissions as p, web_host
from gateway import dashboard_api as d

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "noticeboard": True,
        "speaker_name": "Quill", "speaker_voice": "en_GB-alan-medium",
        "calendar": {"enabled": True, "person": "alex"},
        "mail": {"enabled": True, "person": "alex", "calendar": True},
        "house": {"enabled": True, "domains": ["light", "scene", "todo"], "exclude": ["light.balcony"]},
        "web": {"enabled": True}, "advisor": {"enabled": True, "person": "alex"},
        "model": {"provider": "lmstudio", "default": "some-model", "gateway": True}}
SAM = {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["alex", "sam"],
             "noticeboard": True, "speaker_name": "Home",
             "calendar": {"enabled": True, "free_busy": {"alex": "Alex", "sam": "Sam"}},
             "house": {"enabled": True, "domains": ["light", "scene", "todo"]}, "homelab_alerts": {"enabled": True},
             "web": {"enabled": True},                     # asked for, and still refused: never the household agent
             "model": {"provider": "lmstudio", "default": "m", "gateway": True}}
AGENTS = {"alex": ALEX, "sam": SAM, "household": HOUSEHOLD}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def grid(env, agents=AGENTS, shown=None, sites=None):
    out = p.derive(agents, shown or sorted(agents), env, sites)
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}, out


def level(g, ability, agent):
    return g[ability][agent]["level"]


def test_every_cell_is_on_the_scale_and_says_what_where_and_from_what(env):
    g, out = grid(env)
    assert [lv["id"] for lv in out["scale"]] == ["none", "read", "suggest", "tell", "act"] and out["editable"] is False
    assert {a["id"] for a in out["areas"]} >= {"email", "calendar", "lights", "devices", "lists", "brain", "timers",
                                               "speaker", "web", "skills", "agents", "network", "model"}
    for ability, cells in g.items():
        for agent, c in cells.items():
            assert c["level"] in p.LEVEL_IDS
            assert c["allows"] and c["enforced"] and c["source"], (ability, agent)
            assert not c["source"].startswith("error"), (ability, agent, c)
            assert bool(c["lock_reason"]) == c["locked"], (ability, agent)
            # How strongly it holds: one of the four, the weakest of its parts, each part saying what holds it.
            assert c["strength"] in p.STRENGTH_IDS, (ability, agent)
            assert c["parts"] and all(x["strength"] in p.STRENGTH_IDS and x["what"] and x["where"] for x in c["parts"])
            assert c["strength"] == max((x["strength"] for x in c["parts"]), key=p.STRENGTH_IDS.index)
            assert all(x["strength"] in p.STRENGTH_IDS for x in c["gaps"])
            if c["strength"] == "setting":
                assert not c["locked"], (ability, agent)        # a fixed rule never rests on a setting
    assert [s["id"] for s in out["strengths"]] == ["locked", "checked", "setting", "told"]


def test_strengths_say_which_rules_are_only_words(env):
    g, _ = grid(env)
    s = lambda ab, ag: g[ab][ag]["strength"]
    parts = lambda ab, ag: {x["strength"] for x in g[ab][ag]["parts"]}
    # Calendar: the write is Checked, "tells you afterwards" only Told, so the cell is Told and says both.
    assert s("calendar.own_write", "alex") == "told" and {"checked", "told"} <= parts("calendar.own_write", "alex")
    # Household and Other: another person's event waits for their OK (Checked by the calendar service).
    hw = g["calendar.household_write"]["alex"]
    assert any(x["strength"] == "checked" and "OK" in x["what"] for x in hw["parts"]) and hw["gaps"]
    # Speaker private details: the filter is Checked; what the AI already knows without a tool is a gap, said so.
    pv = g["speaker.private"]["alex"]
    assert pv["strength"] == "checked" and any("without a tool" in x["what"] for x in pv["gaps"])
    # Things the sandbox makes impossible.
    for ab in ("network.network", "email.delete", "brain.own", "model.local"):
        assert s(ab, "alex") == "locked", ab
    assert s("web.search", "household") == "locked" and s("devices.never", "alex") == "checked"
    assert s("lights.quick", "household") == "checked"                       # no model: Logos does it
    assert s("calendar.own_read", "sam") == "setting"                        # just switched off
    # Nothing in the grid says the changes report's POST /changelog is refused (fixed 3 Dec).
    import json as _json
    assert "changelog" not in _json.dumps(g)

def test_email_a_persons_own_agent_reads_and_drafts_in_chat_and_no_agent_ever_sends(env):
    g, _ = grid(env)
    assert level(g, "email.read", "alex") == "read" and g["email.read"]["alex"]["note"] == "no mailbox connected yet"
    assert level(g, "email.draft", "alex") == "suggest" and g["email.draft"]["alex"]["note"] == "in chat only"
    # The household agent never reads email: no token, no sandbox rule, `up` refuses a `mail:` (3 Dec): Locked.
    hh = g["email.read"]["household"]
    assert hh["level"] == "none" and hh["locked"] and hh["strength"] == "locked" and "never" in hh["allows"]
    assert g["email.read"]["sam"]["strength"] == "setting"                    # sam's mail is merely off
    assert g["email.read"]["alex"]["strength"] == "checked" and g["email.delete"]["alex"]["strength"] == "locked"
    assert level(g, "email.read", "sam") == "none" and level(g, "email.draft", "sam") == "none"
    for agent in AGENTS:
        assert level(g, "email.delete", agent) == "none" and g["email.delete"][agent]["locked"]
        # E3 step 2: Send is Suggest for an agent with email (it prepares, its person presses Send), No access for
        # the others; locked everywhere (never a setting, never higher), and no agent's cell can be edited.
        send = g["email.send"][agent]
        assert send["level"] == ("suggest" if agent == "alex" else "none") and send["locked"], agent
        assert "No agent can send" in send["lock_reason"] and "options" not in (send.get("edit") or {})
    send = g["email.send"]["alex"]
    # Nothing is sent from Logos (mail_service.SEND_FROM_LOGOS off): the cell says the mail app, not a Send in Logos.
    assert "own mail app" in send["allows"] and "never send" in send["allows"] and "Settings" not in send["allows"]
    assert [x["strength"] for x in send["parts"]] == ["locked"] and not send.get("note")


def test_save_drafts_follows_each_mailboxs_switch_and_the_table(env, tmp_path):
    """E3 step 1: Act and tell where its person switched drafts on (a login that may write); Suggest (chat only) when
    off or connected read-only; the household admin can lower it, and the mail service is given that."""
    folder = tmp_path / "config" / "logos" / "mail" / "alex"
    folder.mkdir(parents=True)
    write = lambda bid, box: (folder / f"{bid}.json").write_text(json.dumps(box))
    write("aaaa0001", {"kind": "outlook", "address": "a@hotmail.example", "client_id": "c", "refresh_token": "r",
                       "drafts": True})                                          # connected before 4 Dec: read only
    g, _ = grid(env)
    c = g["email.draft"]["alex"]
    assert c["level"] == "suggest" and "reconnect 1 mailbox" in c["note"] and c["strength"] == "setting"
    write("bbbb0001", {"kind": "gmail", "address": "a@gmail.example", "app_password": "x", "drafts": True})
    g, out = grid(env)
    c = g["email.draft"]["alex"]
    assert c["level"] == "tell" and c["note"] == "drafts on in 1 of 2 mailboxes" and c["strength"] == "told"
    assert {pt["strength"] for pt in c["parts"]} == {"checked", "setting", "locked", "told"}
    assert c["edit"]["options"] == ["none", "suggest", "tell"] and "mail service" in c["edit"]["applies"]
    assert next(ab["name"] for a in out["areas"] for ab in a["abilities"] if ab["id"] == "email.draft") == \
        "Save drafts in the mailbox"
    assert level(g, "email.draft", "household") == "none" and g["email.draft"]["household"]["locked"]
    assert "options" not in (g["email.draft"]["household"].get("edit") or {})
    # Lowered in the table: the grid shows it, and the mail service's config carries it.
    low = p.derive(AGENTS, sorted(AGENTS), env, levels={"alex": {"email.draft": "none"}})
    cell = {ab["id"]: ab["cells"] for a in low["areas"] for ab in a["abilities"]}["email.draft"]["alex"]
    assert cell["level"] == "none" and cell["edit"]["changed"] and cell["edit"]["default"] == "tell"
    cfg = mail_host.service_config({"alex": ALEX}, {"alex": "t"}, {}, {"alex": {"email.draft": "none"}})
    assert cfg["agents"]["alex"]["drafts"] == "none"
    assert level(g, "email.delete", "alex") == "none" and g["email.delete"]["alex"]["locked"]
    send = g["email.send"]["alex"]
    assert send["level"] == "suggest" and send["locked"] and not send["note"]      # nothing to reconnect: Logos sends nothing
    assert cell["level"] == "none"                         # drafting turned off: nothing to send either
    low_send = {ab["id"]: ab["cells"] for a in low["areas"] for ab in a["abilities"]}["email.send"]["alex"]
    assert low_send["level"] == "none" and low_send["locked"]


def test_a_connected_mailbox_shows(env, tmp_path):
    box = tmp_path / "config" / "logos" / "mail" / "alex" / "aaaa0001.json"
    box.parent.mkdir(parents=True)
    box.write_text(json.dumps({"kind": "gmail", "address": "a@mail.example", "app_password": "x"}))
    g, _ = grid(env)
    assert g["email.read"]["alex"]["note"] == ""


def test_calendar_own_household_other_and_other_peoples(env):
    g, _ = grid(env)
    assert [level(g, f"calendar.own_{x}", "alex") for x in ("read", "write")] == ["read", "tell"]
    assert [level(g, f"calendar.own_{x}", "household") for x in ("read", "write")] == ["none", "none"]
    for agent in ("alex", "household"):
        assert [level(g, f"calendar.{k}", agent) for k in ("household_read", "household_write", "other_read", "other_write")] \
            == ["read", "tell", "read", "tell"]
    # An agent with no calendar at all.
    assert all(level(g, ab, "sam") == "none" for ab in g if ab.startswith("calendar."))
    # Other people's own calendars: never changed by an agent; a person's agent asks theirs through the noticeboard.
    assert level(g, "calendar.people_write", "alex") == "suggest" and g["calendar.people_write"]["alex"]["locked"]
    assert level(g, "calendar.people_write", "household") == "none" and g["calendar.people_write"]["household"]["locked"]
    assert level(g, "calendar.people_read", "household") == "read" and "busy" not in g["calendar.people_read"]["household"]["note"]
    assert level(g, "calendar.from_email", "alex") == "suggest"
    no_drafts = {**AGENTS, "alex": {**ALEX, "mail": {**ALEX["mail"], "calendar": False}}}
    assert level(grid(env, no_drafts)[0], "calendar.from_email", "alex") == "none"


def test_house_lights_lists_and_the_devices_no_one_gets(env):
    g, _ = grid(env)
    assert level(g, "lights.lights", "alex") == "tell" and g["lights.lights"]["alex"]["note"] == "1 left alone"
    assert level(g, "lights.quick", "household") == "tell" and level(g, "lights.lights", "sam") == "none"
    assert level(g, "lists.household", "alex") == "tell" and level(g, "lists.personal", "alex") == "tell"
    assert level(g, "lists.personal", "household") == "none" and g["lists.personal"]["household"]["locked"]
    for agent in AGENTS:
        assert g["devices.never"][agent]["locked"] and not g["devices.switches"][agent].get("locked")
        assert level(g, "devices.switches", agent) == "none"       # none of these definitions gives it `switch`
        assert "lock" in g["devices.never"][agent]["lock_reason"]
    # A domain the house service does not support: not given (logos-agent up stops), never an error.
    odd = {**AGENTS, "sam": {**SAM, "house": {"enabled": True, "domains": ["fan"]}}}
    assert level(grid(env, odd)[0], "lights.lights", "sam") == "none"


def test_web_speaker_network_model_and_advisor(env):
    g, _ = grid(env, sites={"alex": {"logos_net_example_org_443": {}}})
    assert level(g, "web.search", "alex") == "read"
    assert level(g, "web.search", "household") == "none" and g["web.search"]["household"]["locked"]
    assert level(g, "web.always", "alex") == "act" and g["web.always"]["alex"]["note"] == "1 site"
    assert level(g, "web.ask", "household") == "suggest"                      # both its people decide
    assert level(g, "speaker.guests", "household") == "tell"
    assert level(g, "speaker.guests", "alex") == "none" and g["speaker.guests"]["alex"]["locked"]
    assert level(g, "speaker.answers", "sam") == "none" and level(g, "speaker.say", "alex") == "tell"
    assert all(level(g, "network.network", a) == "none" and g["network.network"][a]["locked"] for a in AGENTS)
    assert level(g, "network.alerts", "household") == "read" and g["network.alerts"]["alex"]["locked"]
    assert level(g, "network.homelab", "household") == "none" and not g["network.homelab"]["household"]["locked"]
    gate = {**AGENTS, "household": {**HOUSEHOLD, "homelab": {"enabled": True, "changes": True}}}
    assert level(grid(env, gate)[0], "network.homelab", "household") == "suggest"
    assert level(g, "model.advisor", "alex") == "suggest" and g["model.advisor"]["household"]["locked"]
    assert all(g["model.paid"][a]["locked"] for a in AGENTS)
    paid = {**AGENTS, "sam": {**SAM, "model": {**SAM["model"], "fallbacks": [{"provider": "anthropic"}]}}}
    assert grid(env, paid)[0]["model.paid"]["sam"]["note"] == "its definition asks for one: refused"


def test_household_add_ons_switch_things_off_and_say_so(env):
    a = p.Agent("alex", {**ALEX, "mail": {**ALEX["mail"], "enabled": False}},
                {"definition": ALEX, "local": {}, "settings": {}, "routines": {}})
    assert "household's add-ons" in a.src("mail.enabled")
    b = p.Agent("alex", ALEX, {"definition": ALEX, "local": {"mail": {"enabled": True}}, "settings": {}})
    assert "alex.local.yaml" in b.src("mail.enabled") and "agents/alex.yaml" in b.src("mail.person")
    assert p.Agent("sam", SAM).src("mail.enabled") == "no `mail.enabled` (not set)"


# ── pinned to the services' own configs: what the grid says is what each service is given ────────────────────────

def test_pinned_mail_service_config(env):
    g, _ = grid(env)
    using = {n: a for n, a in AGENTS.items() if mail_host.uses_mail(a)}
    cfg = mail_host.service_config(using, {n: "t" for n in using}, {})
    assert set(cfg["agents"]) == {n for n in AGENTS if level(g, "email.read", n) != "none"}


def test_pinned_calendar_service_config(env):
    g, _ = grid(env)
    facts = p.Facts(AGENTS, env)
    using = {n: a for n, a in AGENTS.items() if calendar_host.uses_calendar(a)}
    cfg = calendar_host.service_config(using, {n: "t" for n in using}, facts.people(), "pw", household=facts.homes)
    for n in AGENTS:
        full = (cfg["agents"].get(n) or {}).get("full") or {}
        read = (cfg["agents"].get(n) or {}).get("read") or {}
        assert ("personal" in full) == (level(g, "calendar.own_write", n) == "tell")
        assert ("household" in full) == (level(g, "calendar.household_write", n) == "tell")
        assert ("other" in full) == (level(g, "calendar.other_write", n) == "tell")
        assert bool(read and AGENTS[n].get("role") != "household") == (level(g, "calendar.people_write", n) == "suggest")   # it reads, never asks


def test_pinned_house_service_tools(env):
    g, _ = grid(env)
    using = {n: a for n, a in AGENTS.items() if house_host.uses_house(a)}
    cfg = house_host.service_config(using, {n: "t" for n in using}, {"url": "http://ha.invalid", "token": "x"})
    svc = house_service.Service(None, cfg["agents"], personal=types.SimpleNamespace(lock=threading.RLock()))
    for n in AGENTS:
        tools = {t["name"] for t in house_service.tools_for(svc, n)} if n in using else set()
        assert ("set_lights" in tools) == (level(g, "lights.lights", n) == "tell")
        assert ("activate_scene" in tools) == (level(g, "lights.scenes", n) == "tell")
        assert ("list_items" in tools) == (level(g, "lists.household", n) == "tell")
        assert ("move_list" in tools) == (level(g, "lists.personal", n) == "tell")
    assert set(house_service.SUPPORTED_DOMAINS) == set(house_host.SUPPORTED_DOMAINS)


def test_pinned_web_reader_config(env):
    g, _ = grid(env)
    cfg = web_host.reader_config(AGENTS, {n: "t" for n in AGENTS}, [], [])
    assert set(cfg["agents"]) == {n for n in AGENTS if level(g, "web.search", n) == "read"}
    assert web_host.page_reader(AGENTS, "127.0.0.1")["never"] == ["household"]


# ── the endpoint: who sees which agents ────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def call(monkeypatch, env):
    runtime = types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
    who = {}
    monkeypatch.setattr(d, "_user", lambda request: who["user"])

    def run(username, role="user"):
        who["user"] = {"id": "u", "username": username, "display_name": username, "role": role}

        async def go():
            app = web.Application()
            p.register(app)
            async with TestClient(TestServer(app)) as c:
                r = await c.get("/api/v2/permissions")
                return r.status, await r.json()
        return asyncio.run(go())
    return run


def test_people_see_their_own_agents_and_the_households_and_the_admin_sees_all(call):
    s, sams = call("sam")
    assert s == 200 and [a["name"] for a in sams["agents"]] == ["sam", "household"] and not sams["admin"]
    assert all(set(ab["cells"]) == {"sam", "household"} for ar in sams["areas"] for ab in ar["abilities"])
    _, alexs = call("alex")
    assert [a["name"] for a in alexs["agents"]] == ["alex", "household"]
    _, admin = call("robin", role="admin")
    assert {a["name"] for a in admin["agents"]} == {"alex", "sam", "household"} and admin["admin"]
    assert not any(a["yours"] for a in admin["agents"])
    _, stranger = call("robin")
    assert stranger["agents"] == []
