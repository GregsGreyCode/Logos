"""gateway/households.py (F50): households on one Logos, and the calendar walls that follow them."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from gateway import households as hh

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_calendar_host_hh", REPO / "gateway" / "calendar_host.py")
ch = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ch
spec.loader.exec_module(ch)

# Made-up people: Alex and Sam share the household agent; Kim was added from the dashboard, in no household.
AGENTS = {
    "alex": {"calendar": {"enabled": True, "person": "alex"}},
    "sam": {"display_name": "Sam's agent", "calendar": {"enabled": True, "person": "sam"}},
    "kim": {"calendar": {"enabled": True, "person": "kim", "free_busy": {"alex": "Alex"}}},
    "household": {"role": "household", "owners": ["alex", "sam"],
                  "calendar": {"enabled": True, "free_busy": {"alex": "Alex", "kim": "Kim"}}},
}
PEOPLE = ["alex", "kim", "sam"]


@pytest.fixture
def env(tmp_path):
    return {"LOGOS_PEOPLE_DIR": str(tmp_path / "people")}


def config(household):
    return ch.service_config(AGENTS, {n: "t" + n for n in AGENTS}, PEOPLE, "pw",
                             {p: "r" + p for p in PEOPLE}, household, {p: "e" + p for p in PEOPLE})


def test_an_install_without_the_file_is_one_household_and_nothing_changes(env):
    assert hh.read(env) is None
    homes = hh.homes(env, AGENTS)
    assert homes == {"alex": "household", "sam": "household"}
    # The calendar service's whole configuration is the same as with the old rule (the household agent's owners).
    assert config(homes) == config(ch.household_people(AGENTS)) == config(None)
    # No household agent and no file: no walls, as before.
    assert hh.homes(env, {"alex": AGENTS["alex"]}) is None
    assert not hh.path(env).exists()                      # reading never writes


def test_the_first_change_writes_the_file_with_the_household_as_it_was(env):
    data = hh.materialise(env, AGENTS)
    assert data["households"][0]["id"] == "household" and data["households"][0]["agent"] == "household"
    hid = hh.create(data, "The Rivers", taken=PEOPLE)
    assert hid == "rivers"
    hh.write(env, data)
    assert oct(hh.path(env).stat().st_mode & 0o777) == "0o600"
    assert hh.homes(env, AGENTS) == {"alex": "household", "sam": "household"}    # an empty household changes nothing
    assert hh.materialise(env, AGENTS) == hh.read(env)                            # safe to run again


def test_moving_someone_moves_their_calendar_wall(env):
    data = hh.materialise(env, AGENTS)
    rivers = hh.create(data, "Rivers")
    hh.move(data, "kim", rivers)
    hh.move(data, "sam", rivers)                         # Sam still owns the household agent: the choice wins
    hh.write(env, data)
    homes = hh.homes(env, AGENTS)
    assert homes == {"alex": "household", "sam": "rivers", "kim": "rivers"}
    a = config(homes)["agents"]
    paths = lambda v: {c["path"] for k in ("full", "read") for c in v[k].values()} | {p for c in v["busy"].values() for p in c["paths"]}
    # Sam and Kim now see each other, and nothing of Alex's or of the first household's shared calendars.
    assert "/kim/personal/" in paths(a["sam"]) and "/sam/personal/" in paths(a["edit:kim"])
    for key in ("sam", "kim", "person:sam", "edit:kim"):
        assert not {"/alex/personal/", "/household/calendar/", "/household/birthdays/"} & paths(a[key]), key
    # Alex and the first household's agent see neither of them any more.
    for key in ("alex", "household", "person:alex", "edit:alex"):
        assert not {"/sam/personal/", "/kim/personal/"} & paths(a[key]), key
    assert set(a["household"]["read"]) == {"alex"} and a["household"]["busy"] == {}
    # Moved back: as at the start.
    hh.move(data, "sam", "household")
    hh.move(data, "kim", "")
    hh.write(env, data)
    assert config(hh.homes(env, AGENTS)) == config(None)


def test_may_see_by_household():
    homes = {"alex": "household", "sam": "household", "kim": "rivers", "jo": "rivers"}
    assert ch.may_see("alex", "sam", homes) and not ch.may_see("alex", "kim", homes)
    assert ch.may_see("kim", "jo", homes) and not ch.may_see("kim", "alex", homes)
    assert not ch.may_see("nobody", "alex", homes) and not ch.may_see("", "alex", homes)
    assert ch.may_see(None, "alex", homes) and not ch.may_see(None, "kim", homes)        # the first household's agent
    assert ch.may_see(None, "kim", homes, "rivers") and not ch.may_see(None, "alex", homes, "rivers")
    assert ch.may_see("kim", "alex", None)                                                # no households: everyone
    # The old form (one household's list) means the same as the first household.
    assert all(ch.may_see(v, o, ["alex", "sam"]) == ch.may_see(v, o, {"alex": "household", "sam": "household"})
               for v in ("alex", "sam", "kim", None) for o in PEOPLE)


def test_phones_get_view_links_only_inside_their_household(tmp_path):
    import subprocess
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "service-password").write_text("pw\n")
    (etc / "users").write_text("logos-service:$2b$04$x\nalex:$2b$12$a\nsam:$2b$12$s\nkim:$2b$12$k\njo:$2b$12$j\n")
    coll = tmp_path / "collections" / "collection-root"
    for p in ("alex", "sam", "kim", "jo"):
        (coll / p / "personal").mkdir(parents=True)
    req = {"config": "", "rights": "", "gitignore": "", "busyview": ch.BUSYVIEW_FILE.read_text(), "service": "logos-service",
           "shared_props": ch.calendar_props("Household", "#2e7d32"), "add": None,
           "members": ["alex", "sam"], "homes": {"alex": "household", "sam": "household", "kim": "rivers", "jo": "rivers"}}
    out = subprocess.run([sys.executable, "-c", ch.SETUP, str(tmp_path)], input=json.dumps(req), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    links = lambda p: sorted(x.name for x in (coll / p).iterdir() if x.name.startswith("view-"))
    assert links("alex") == ["view-sam"] and links("kim") == ["view-jo"] and links("jo") == ["view-kim"]
    assert (coll / "alex" / "household").is_symlink() and not (coll / "kim" / "household").exists()


def test_names_ids_and_limits(env):
    data = hh.materialise(env, AGENTS)
    assert hh.create(data, "Household 2") == "household-2"
    assert hh.create(data, "  Grand’s   house ") == "grands-house"
    with pytest.raises(hh.HouseholdError):
        hh.create(data, "grand’s house")                 # the same name
    with pytest.raises(hh.HouseholdError):
        hh.create(data, "")
    assert hh.create(data, "Kim", taken=["kim"]) == "kim-2"          # never a person's or an agent's name
    with pytest.raises(hh.HouseholdError):
        hh.move(data, "kim", "nowhere")
    hh.rename(data, "kim-2", "Kim’s")
    assert hh.find(data, "kim-2")["name"] == "Kim’s"
    with pytest.raises(hh.HouseholdError):
        hh.remove(data, "household", {})
    hh.move(data, "jo", "kim-2")
    with pytest.raises(hh.HouseholdError):
        hh.remove(data, "kim-2", hh.homes_of(data, AGENTS))           # not while someone is in it
    hh.move(data, "jo", "")
    hh.remove(data, "kim-2", hh.homes_of(data, AGENTS))
    assert "jo" not in hh.homes_of(data, AGENTS)
    assert hh.agent_name("household") == "household" and hh.agent_name("rivers") == "household-rivers"


def test_a_file_that_cannot_be_read_keeps_the_walls_and_is_never_written_over(env):
    # 7 Dec: it counted as no file, so the walls fell and the next change wrote one household over all of them.
    data = hh.materialise(env, AGENTS, PEOPLE)
    rivers = hh.create(data, "The Rivers")
    hh.move(data, "kim", rivers)
    hh.set_admin(data, rivers, "kim", True, hh.homes_of(data, AGENTS))
    hh.write(env, data)
    good = hh.path(env).read_text()
    hh.path(env).write_text(good[: len(good) // 2])                     # a slip in a hand edit
    assert hh.broken(env) and hh.read(env) == {"households": [], "people": {}, "broken": True}
    assert hh.homes(env, AGENTS) == {}                                  # walls, with nobody inside any
    w = hh.Where(env, AGENTS)
    assert w.person("alex") is None and w.homes is not None and hh.admin_households(hh.read(env), "kim") == []
    with pytest.raises(hh.HouseholdError, match="cannot be read"):
        hh.materialise(env, AGENTS, PEOPLE)
    with pytest.raises(hh.HouseholdError, match="cannot be read"):
        hh.write(env, data)
    assert hh.path(env).read_text() == good[: len(good) // 2]           # still as it was, to be mended
    house = {"role": "household", "owners": ["alex", "sam"], "matrix": {"allowed_users": ["@alex:x"]}, "house": {"enabled": True}}
    before = json.dumps(house, sort_keys=True)
    hh.fit_owners(house, env)
    hh.apply_addons(house, env)
    assert json.dumps(house, sort_keys=True) == before                  # nobody moved, nothing switched off
    for bad in ("[]", '{"households": {}}', ""):
        hh.path(env).write_text(bad)
        assert hh.broken(env)
    hh.path(env).write_text(good)
    assert not hh.broken(env) and hh.homes(env, AGENTS)["kim"] == rivers


def test_a_save_keeps_the_file_before_it(env):
    data = hh.materialise(env, AGENTS, PEOPLE)
    hh.write(env, data)
    bak = hh.path(env).with_suffix(".json.bak")
    assert not bak.exists()
    first = hh.path(env).read_text()
    hh.create(data, "The Rivers")
    hh.write(env, data)
    assert bak.read_text() == first and bak.stat().st_mode & 0o777 == 0o600
    assert len(hh.read(env)["households"]) == 2


def test_someone_gone_for_good_is_taken_out_of_the_file():
    data = {"households": [{"id": "household", "admins": ["Sam", "alex"]}, {"id": "rivers", "admins": ["sam"]}],
            "people": {"sam": "rivers", "alex": "household"}}
    assert hh.forget(data, "sam") and not hh.forget(data, "sam")
    assert data == {"households": [{"id": "household", "admins": ["alex"]}, {"id": "rivers", "admins": []}],
                    "people": {"alex": "household"}}


# ── the endpoints (admin only) ────────────────────────────────────────────────────────────────

from tests.unit.test_people import GARY, HOUSEHOLD, Runtime  # noqa: E402


@pytest.fixture
def api(tmp_path, monkeypatch):
    import asyncio
    import yaml
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    import gateway.auth.db as auth_db
    from gateway import households_api
    from gateway.auth.middleware import auth_middleware
    from gateway.auth.tokens import issue_access_token
    monkeypatch.setenv("LOGOS_JWT_SECRET", "test-secret-" + "x" * 32)
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    (repo / "agents" / "household.yaml").write_text(yaml.safe_dump({**HOUSEHOLD, "owners": ["gary", "bela"]}))
    (repo / "agents" / "gary.yaml").write_text(yaml.safe_dump(GARY))
    env = {"HOME": str(tmp_path / "home"), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    (tmp_path / "config" / "logos").mkdir(parents=True)
    (tmp_path / "config" / "logos" / "home-assistant").touch()       # Home Assistant is set up on this machine
    rt = Runtime(repo, env)
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    auth_db.init_db(tmp_path / "db")
    admin = auth_db.create_user("g@example.org", "gary", "x", role="admin", display_name="Alex")
    member = auth_db.create_user("b@example.org", "bela", "x", display_name="Sam")
    auth_db.create_user("k@example.org", "kim", "x", display_name="Kim")
    applied = []
    monkeypatch.setattr(households_api, "apply_walls", lambda r: applied.append(1) or "ok")

    class Backend:
        runtime = rt

    def call(method, path, body=None, who=admin):
        async def flow():
            app = web.Application(middlewares=[auth_middleware])
            app["sandbox_backend"] = Backend()
            households_api.register(app)
            async with TestClient(TestServer(app)) as client:
                client.session.cookie_jar.update_cookies({"csrf_token": "c", "access_token":
                                                          issue_access_token(who["id"], who["email"], who["role"])})
                r = await client.request(method, path, headers={"X-CSRF-Token": "c"},
                                         **({"json": body} if body is not None else {}))
                data = await r.json(content_type=None)
                if app.get("households_task"):
                    await app["households_task"]
                return r.status, data
        return asyncio.run(flow())
    return {"call": call, "member": member, "env": env, "rt": rt, "applied": applied}


def test_the_page_lists_the_one_household_and_an_admin_only_sees_it(api):
    code, d = api["call"]("GET", "/api/v2/households")
    assert code == 200 and d["walls"] and not d["saved"]
    [first] = d["households"]
    assert first["id"] == "household" and first["agent"] == "household" and first["agent_name"] == "Household agent"
    assert [m["username"] for m in first["members"]] == ["bela", "gary"]
    assert [p["username"] for p in d["outside"]] == ["kim"]
    assert api["call"]("GET", "/api/v2/households", who=api["member"])[0] == 403
    assert api["call"]("POST", "/api/v2/households", {"name": "X"}, who=api["member"])[0] == 403
    assert api["call"]("PUT", "/api/v2/households/people/kim", {"household": "household"}, who=api["member"])[0] == 403
    assert not hh.path(api["env"]).exists()                 # looking changes nothing


def test_an_admin_makes_a_household_and_moves_people(api):
    call = api["call"]
    code, d = call("POST", "/api/v2/households", {"name": "The Rivers"})
    assert code == 201 and d["id"] == "rivers"
    rivers = next(h for h in d["households"] if h["id"] == "rivers")
    assert rivers["agent"] is None and rivers["agent_state"] == "none" and rivers["members"] == []
    assert call("POST", "/api/v2/households", {"name": "the rivers"})[0] == 400
    code, d = call("PUT", "/api/v2/households/people/kim", {"household": "rivers"})
    assert code == 200 and api["applied"]                    # the calendars follow at once
    assert [m["username"] for m in next(h for h in d["households"] if h["id"] == "rivers")["members"]] == ["kim"]
    assert d["outside"] == []
    code, d = call("PUT", "/api/v2/households/people/bela", {"household": "rivers"})
    assert [m["username"] for m in d["households"][0]["members"]] == ["gary"]
    assert hh.homes(api["env"], {"household": {**HOUSEHOLD, "owners": ["gary", "bela"]}}) == \
        {"gary": "household", "bela": "rivers", "kim": "rivers"}
    assert call("PUT", "/api/v2/households/people/nobody", {"household": "rivers"})[0] == 400
    assert call("PUT", "/api/v2/households/people/kim", {"household": "nowhere"})[0] == 400
    assert call("DELETE", "/api/v2/households/rivers")[0] == 400           # not while people are in it
    assert call("PATCH", "/api/v2/households/rivers", {"name": "Rivers"})[1]["households"][1]["name"] == "Rivers"
    call("PUT", "/api/v2/households/people/kim", {"household": ""})
    call("PUT", "/api/v2/households/people/bela", {"household": "household"})
    code, d = call("DELETE", "/api/v2/households/rivers")
    assert code == 200 and [h["id"] for h in d["households"]] == ["household"]
    assert call("DELETE", "/api/v2/households/household")[0] == 400


# ── phase 2: a household agent for another household ─────────────────────────────────────────

from tests.unit.test_people import Matrix as _Matrix  # noqa: E402


class FakeMatrix(_Matrix):
    def household_room(self, token, name, invitees, household=""):
        self.rooms.append((token, name, tuple(invitees)))
        return "!rivers:home.test"

    def find_household_room(self, token, household):
        return ""

    # the made room, as the household agent (its own, so the creator) sees it: only the agent in it; ``invites`` is who it asked
    invites: list = []
    refuse_invites = False

    def create_event(self, token, room):
        return {"sender": self.user_id("household-rivers-agent"), "content": {"room_version": "12"}}

    def room_state(self, token, room, kind, key=""):
        return {} if kind == "m.room.name" else {"users": {}, "invite": 0, "kick": 50}

    def set_room_state(self, token, room, kind, content, key=""):
        return {}

    def room_members(self, token, room):
        return {self.user_id("household-rivers-agent"): {"membership": "join", "sender": "", "was": ""}}

    def invite(self, token, room, user_id):
        self.invites = [*self.invites, user_id]
        return {"errcode": "M_FORBIDDEN"} if self.refuse_invites else {}


class FakeCalendar:
    def __init__(self):
        self.ups = 0

    def running(self):
        return True

    def up(self):
        self.ups += 1
        return True


def add_kim(api):
    """Kim was added from the dashboard: a chat account, a calendar, joined the first household's agent."""
    import yaml
    from gateway import agent_runtime as ar
    folder = ar.private_agents_dir(api["env"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "kim.yaml").write_text(yaml.safe_dump({
        "name": "kim", "owners": ["kim"], "calendar": {"enabled": True, "person": "kim"},
        "person": {"username": "kim", "display_name": "Kim", "household": True, "matrix_id": "@kim:home.test"}}))
    return folder


def test_another_household_gets_its_own_agent(api):
    import gateway.auth.db as auth_db
    from gateway import household_agents as ha
    rt, env = api["rt"], api["env"]
    folder = add_kim(api)
    assert "kim" in rt.load("household")["owners"]                         # as before F50
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "rivers"})
    assert "kim" not in rt.load("household")["owners"]                     # moved: the first household's agent lets go
    assert "@kim:home.test" not in rt.load("household")["matrix"]["allowed_users"]
    mx, cal = FakeMatrix(), FakeCalendar()
    mx.taken |= {"kim"}
    steps = ha.set_up(rt, env, "rivers", auth_db, matrix=mx, calendar=cal)
    assert [s["state"] for s in steps] == ["ok"] * 4, steps
    path = folder / "household-rivers.yaml"
    assert path.exists() and oct(path.stat().st_mode & 0o777) == "0o600"
    assert path.read_text().startswith("# Written by Logos (Household)")
    agent = rt.load("household-rivers")
    assert agent["role"] == "household" and agent["household_id"] == "rivers" and agent["owners"] == ["kim"]
    assert agent["display_name"] == "The Rivers household agent" and agent["soul"] == "souls/household/soul.md"
    assert agent["matrix"]["allowed_users"] == ["@kim:home.test"] and agent["matrix"]["home_room"] == "!rivers:home.test"
    for never in ("web", "house", "speaker_name", "homelab_alerts", "changes", "advisor"):
        assert never not in agent, never
    assert agent["calendar"]["free_busy"] == {"kim": "Kim"} and agent["providers"] == []
    assert "household-rivers" in rt.ups and cal.ups == 1
    assert hh.read(env)["households"][1]["agent"] == "household-rivers"
    # The agents' calendars: each household's agent reads its own people's calendars (read only).
    agents = {n: rt.load(n) for n in rt.defined()}
    homes = hh.homes(env, agents)
    assert homes == {"gary": "household", "bela": "household", "kim": "rivers"}
    cal_agents = {n: a for n, a in agents.items() if (a.get("calendar") or {}).get("enabled")}
    cfg = ch.service_config(cal_agents, {n: "t" for n in cal_agents}, ["bela", "gary", "kim"], "pw", None, homes)["agents"]
    assert set(cfg["household-rivers"]["read"]) == {"kim"} and "kim" not in cfg["household"]["read"]
    # Its own Household, Other, Birthdays and Anniversaries (phase 3), never the first household's; Kim's the same.
    for key in ("household-rivers", "kim"):
        assert {c["path"] for c in cfg[key]["full"].values()} >= {
            "/household-rivers/calendar/", "/household-rivers/other/", "/household-rivers/birthdays/",
            "/household-rivers/anniversaries/"}, key
        assert not any(c["path"].startswith("/household/") for c in cfg[key]["full"].values()), key
    assert cfg["household"]["full"]["birthdays"]["path"] == "/household/birthdays/"
    # Again: nothing is made twice.
    steps = ha.set_up(rt, env, "rivers", auth_db, matrix=mx, calendar=cal)
    assert {s["id"]: s["detail"] for s in steps}["definition"] == "Kept from before" and len(mx.rooms) == 1
    # Someone moved in later becomes one of its owners; the page shows its agent.
    api["call"]("PUT", "/api/v2/households/people/gary", {"household": "rivers"})
    assert rt.load("household-rivers")["owners"] == ["kim", "gary"]
    assert "gary" not in rt.load("household")["owners"]
    rivers = next(h for h in api["call"]("GET", "/api/v2/households")[1]["households"] if h["id"] == "rivers")
    assert rivers["agent"] == "household-rivers" and rivers["agent_state"] == "running"


def test_the_first_households_agent_is_never_made_here(api):
    import gateway.auth.db as auth_db
    from gateway import household_agents as ha
    with pytest.raises(hh.HouseholdError):
        ha.set_up(api["rt"], api["env"], "household", auth_db)
    assert api["call"]("POST", "/api/v2/households/household/agent", {})[0] == 400
    assert api["call"]("POST", "/api/v2/households/nowhere/agent", {})[0] == 404


# ── phase 3: every part follows households ────────────────────────────────────────────────────

def test_each_household_gets_its_own_shared_calendars_on_phones(tmp_path):
    import subprocess
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "service-password").write_text("pw\n")
    (etc / "users").write_text("logos-service:$2b$04$x\nalex:$2b$12$a\nsam:$2b$12$s\nkim:$2b$12$k\n")
    coll = tmp_path / "collections" / "collection-root"
    for p in ("alex", "sam", "kim"):
        (coll / p / "personal").mkdir(parents=True)
    props = {"shared_props": ch.calendar_props("Household", "#2e7d32"), "other_props": ch.calendar_props("Other", "#eab308"),
             "birthdays_props": ch.calendar_props("Birthdays", ch.BIRTHDAYS_COLOUR),
             "anniversaries_props": ch.calendar_props("Anniversaries", ch.ANNIVERSARIES_COLOUR)}
    req = {"config": "", "rights": "", "gitignore": "", "busyview": ch.BUSYVIEW_FILE.read_text(), "service": "logos-service", "add": None, **props}

    def run(homes):
        host = type("H", (), {"homes": lambda self: homes})()
        r = {**req, **ch.CalendarHost.walls_request(host)}
        out = subprocess.run([sys.executable, "-c", ch.SETUP, str(tmp_path)], input=json.dumps(r), capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
    link = lambda p, l: str((coll / p / l).readlink()) if (coll / p / l).is_symlink() else None
    run({"alex": "household", "sam": "household"})              # as before: one household, Kim in none
    assert link("sam", "household") == "../household/calendar" and link("kim", "household") is None
    assert not (coll / "household-rivers").exists()
    run({"alex": "household", "sam": "rivers", "kim": "rivers"})
    props_of = lambda sub: json.loads((coll / "household-rivers" / sub / ".Radicale.props").read_text())["D:displayname"]
    assert [props_of(s) for s in ("calendar", "other", "birthdays", "anniversaries")] == ["Household", "Other", "Birthdays", "Anniversaries"]
    assert link("sam", "household") == "../household-rivers/calendar" and link("kim", "birthdays") == "../household-rivers/birthdays"
    assert link("alex", "household") == "../household/calendar"
    assert sorted(x.name for x in (coll / "sam").iterdir() if x.name.startswith("view-")) == ["view-kim"]
    run({"alex": "household"})                                   # out of all households: nothing shared is left
    assert link("sam", "household") is None and link("kim", "anniversaries") is None
    assert (coll / "household-rivers" / "calendar").is_dir()     # the calendars themselves are kept


def test_agents_of_different_households_do_not_write_to_each_other(tmp_path):
    nb_spec = importlib.util.spec_from_file_location("logos_noticeboard_hh", REPO / "gateway" / "noticeboard.py")
    nb = importlib.util.module_from_spec(nb_spec)
    nb_spec.loader.exec_module(nb)
    host_spec = importlib.util.spec_from_file_location("logos_noticeboard_host_hh", REPO / "gateway" / "noticeboard_host.py")
    host = importlib.util.module_from_spec(host_spec)
    host_spec.loader.exec_module(host)
    agents = {"alex": {"owners": ["alex"]}, "kim": {"owners": ["kim"]}, "household": {"role": "household", "owners": ["alex"]},
              "household-rivers": {"role": "household", "household_id": "rivers", "owners": ["kim"]}}
    tokens = {n: "t" + n for n in agents}
    # No households file: exactly the configuration there was, nobody kept apart.
    assert host.agent_households(agents, None) is None
    plain = host.build_config(agents, tokens)
    assert all("household" not in a for a in plain["agents"].values())
    cfg = host.build_config(agents, tokens, host.agent_households(agents, {"alex": "household", "kim": "rivers"}))
    assert {n: a["household"] for n, a in cfg["agents"].items()} == {
        "alex": "household", "kim": "rivers", "household": "household", "household-rivers": "rivers"}
    board = nb.Board(str(tmp_path / "nb.db"), cfg["agents"], clock=lambda: 1_800_000_000.0)
    assert [a["name"] for a in board.directory("kim")] == ["household-rivers"]
    with pytest.raises(nb.Rejected):
        board.send("kim", "household", "shared_change", "Add milk to the list")      # not its household's agent
    with pytest.raises(nb.Rejected):
        board.send("kim", "alex", "question", "Free on Sunday?")
    assert board.send("kim", "household-rivers", "shared_change", "Add milk to the list")["status"] == "sent"
    assert board.send("alex", "household", "shared_change", "Add bread to the list")["status"] == "sent"
    old = nb.Board(str(tmp_path / "nb2.db"), plain["agents"], clock=lambda: 1_800_000_000.0)
    assert old.send("kim", "alex", "question", "Free on Sunday?")["status"] == "sent"      # as before without households


def test_home_and_lists_follow_the_household_agents_owners(api):
    from gateway import agent_chat, home
    rt = api["rt"]
    add_kim(api)
    shown = lambda who: {n: {"owners": a.get("owners"), "definition": a} for n in rt.defined()
                         for a in [rt.load(n)] if agent_chat.may_use(a.get("owners"), who)}
    house = {"enabled": True, "domains": ["light", "scene", "todo"]}
    import yaml
    path = api["rt"].repo / "agents" / "household.yaml"
    path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text()), "house": house}))
    assert "household" in shown("kim") and home.lists_agent(shown("kim"), "kim") == ("household", False)
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "rivers"})
    assert "household" not in shown("kim")                    # no Home, Lists, chats or notifications of theirs
    assert home.lists_agent(shown("kim"), "kim") == (None, False)
    assert home.house_agent(shown("kim"), "kim") is None
    assert "household" in shown("bela")


from tests.unit.test_people import world  # noqa: E402,F401  (the People fixture)


def test_add_a_person_straight_into_another_household(world):
    import gateway.auth.db as auth_db
    from gateway import agent_runtime as ar
    rt, env, mgr = world["rt"], world["env"], world["mgr"]
    assert "households" not in mgr.offers()                  # one household: the form is as before
    data = hh.materialise(env, {n: rt.load(n) for n in rt.defined()})
    hh.create(data, "The Rivers")
    hh.write(env, data)
    assert [x["id"] for x in mgr.offers()["households"]] == ["household", "rivers"]
    user = auth_db.create_user("ann@example.org", "ann", "x", display_name="Ann", status="pending")
    auth_db.update_user(user["id"], status="active")
    opts = {"chat": True, "calendar": True, "household": True, "household_id": "rivers", "email": True}
    mgr.accept_accounts("ann", "Ann", "a long password", opts)
    world["rt"].phases_["household"] = "Ready"
    steps = mgr.set_up_agent("ann", "Ann", opts)
    by = {s["id"]: s for s in steps}
    assert by["household"]["state"] == "skipped" and "no household agent yet" in by["household"]["detail"]
    definition = yaml_load(ar.private_agents_dir(env) / "ann.yaml")
    assert definition["person"]["household"] is False                # not the first household's agent
    assert "ann" not in rt.load("household")["owners"] and "household" not in rt.ups
    agents = {n: rt.load(n) for n in rt.defined()}
    assert hh.homes(env, agents)["ann"] == "rivers"


def yaml_load(path):
    import yaml
    return yaml.safe_load(path.read_text())


# ── phase 4: add-ons ─────────────────────────────────────────────────────────────────────────

def test_add_ons_change_nothing_without_the_file_and_switch_parts_off_with_it(api):
    import yaml
    rt, env = api["rt"], api["env"]
    repo = rt.repo / "agents"
    house = {"enabled": True, "domains": ["light", "scene", "todo"]}
    hfile = repo / "household.yaml"
    hfile.write_text(yaml.safe_dump({**yaml.safe_load(hfile.read_text()), "house": house, "speaker_name": "Home",
                                     "speaker_wake": ["Hey Home"]}))
    gfile = repo / "gary.yaml"
    gfile.write_text(yaml.safe_dump({**yaml.safe_load(gfile.read_text()), "house": house, "speaker_name": "Juno",
                                     "mail": {"enabled": True, "person": "gary", "calendar": True}}))
    before = {n: rt.load(n) for n in ("household", "gary")}
    assert before["household"]["house"]["enabled"] and before["gary"]["mail"]["enabled"]
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})    # the file now exists, nothing switched off
    assert {n: rt.load(n) for n in ("household", "gary")} == before
    # Switched off for the first household: its agents' definitions follow, so every part that reads them does.
    code, d = api["call"]("PATCH", "/api/v2/households/household", {"addons": {"lists": False, "voice": False, "drafts": False}})
    assert code == 200 and d["households"][0]["lists_mode"] == "off"
    hh_agent, gary = rt.load("household"), rt.load("gary")
    assert hh_agent["house"]["enabled"] and hh_agent["house"]["domains"] == ["light", "scene"]
    assert "speaker_name" not in hh_agent and "speaker_wake" not in hh_agent and "speaker_name" not in gary
    assert gary["mail"]["enabled"] and gary["mail"]["calendar"] is False
    api["call"]("PATCH", "/api/v2/households/household", {"addons": {"house": False, "email": False, "lists": True}})
    assert rt.load("household")["house"]["enabled"] is False and rt.load("gary")["mail"]["enabled"] is False
    d = api["call"]("GET", "/api/v2/households")[1]
    assert d["households"][0]["lists_mode"] == "prepared"
    # Another household cannot have Home Assistant or the speaker yet.
    code, out = api["call"]("PATCH", "/api/v2/households/rivers", {"addons": {"house": True}})
    assert code == 400 and "Home Assistant" in out["message"]
    assert api["call"]("PATCH", "/api/v2/households/rivers", {"addons": {"nope": True}})[0] == 400


def test_the_speaker_add_on_goes_with_the_speakers_household():
    """The speaker's add-on is for the household the speaker belongs to (configured, else the first): with one
    household, or none configured, as before."""
    two = {"households": [{"id": hh.FIRST, "name": "Home", "addons": {}}, {"id": "rivers", "name": "The Rivers", "addons": {}}],
           "people": {}}
    assert hh.blocked(two, hh.FIRST) == {} and set(hh.blocked(two, "rivers")) == {"house", "voice"}
    assert hh.blocked(two, "rivers")["voice"] == hh.FIRST_ONLY["voice"]                 # the wording as before
    with pytest.raises(hh.HouseholdError):
        hh.set_addons(two, "rivers", {"voice": True})
    # The speaker given to the Rivers: they can turn it on; the first household can turn it off, not on again.
    for env, data in (({hh.SPEAKER_ENV: "rivers"}, two), ({}, {**two, "speaker": "rivers"})):
        data = json.loads(json.dumps(data))
        assert hh.speaker_home(data, env) == "rivers" and set(hh.blocked(data, "rivers", env)) == {"house"}
        assert hh.set_addons(data, "rivers", {"voice": True}, env)["voice"] is True
        assert "belongs to another household" in hh.blocked(data, hh.FIRST, env)["voice"]
        assert hh.set_addons(data, hh.FIRST, {"voice": False}, env)["voice"] is False
        with pytest.raises(hh.HouseholdError):
            hh.set_addons(data, hh.FIRST, {"voice": True}, env)
        with pytest.raises(hh.HouseholdError):
            hh.set_addons(data, "rivers", {"house": True}, env)                     # Home Assistant stays the first's
    # A configured household that does not exist: the first, as before.
    assert hh.speaker_home(two, {hh.SPEAKER_ENV: "nowhere"}) == hh.FIRST and hh.speaker_home(None) == hh.FIRST


def test_the_speaker_add_on_through_the_page(api):
    env = api["env"]
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    d = api["call"]("GET", "/api/v2/households")[1]
    assert [x["blocked"] for x in d["households"]][0] == {}
    assert set(d["households"][1]["blocked"]) == {"house", "voice"}
    assert api["call"]("PATCH", "/api/v2/households/rivers", {"addons": {"voice": True}})[0] == 400
    data = hh.read(env)
    data["speaker"] = "rivers"
    hh.write(env, data)
    code, d = api["call"]("PATCH", "/api/v2/households/rivers", {"addons": {"voice": True}})
    assert code == 200 and d["households"][1]["addons"]["voice"] is True and set(d["households"][1]["blocked"]) == {"house"}
    assert "voice" in d["households"][0]["blocked"]


def test_prepared_lists_are_kept_by_logos(api):
    from gateway import prepared_lists as pl
    from gateway import households_api
    rt, env = api["rt"], api["env"]
    assert pl.get(rt, "kim") is None and pl.apply(rt, "kim", "add", {"list": "x", "items": ["y"]}) is None   # no file
    assert households_api.person_addon(rt, "kim", "widgets") is True
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "rivers"})
    assert pl.get(rt, "gary") is None                         # the first household's lists are Home Assistant's
    assert pl.get(rt, "kim") == {"lists": [], "note": pl.NOTE, "prepared": True}
    assert pl.apply(rt, "kim", "create", {"name": "Shopping", "shared": True})["ok"]
    assert pl.apply(rt, "kim", "add", {"list": "shopping", "items": ["Milk"]})["ok"]
    assert pl.apply(rt, "kim", "add", {"list": "Shopping", "items": ["Bread"]})["ok"]
    assert pl.apply(rt, "kim", "tick", {"list": "Shopping", "items": ["milk"]})["ok"]
    assert pl.apply(rt, "kim", "change", {"list": "Shopping", "item": "Bread", "new_title": "Rye bread", "due": "2026-12-01"})["ok"]
    got = pl.get(rt, "kim")["lists"][0]
    assert got["name"] == "Shopping" and [(i["text"], i["done"]) for i in got["items"]] == [("Milk", True), ("Rye bread", False)]
    assert [i["text"] for i in pl.get(rt, "kim", done=False)["lists"][0]["items"]] == ["Rye bread"]   # Home's card
    # in another order (1 Dec): top, bottom, after or before another; a ticked one stays put
    for t in ("Eggs", "Jam"):
        pl.apply(rt, "kim", "add", {"list": "Shopping", "items": [t]})
    texts = lambda: [i["text"] for i in pl.get(rt, "kim")["lists"][0]["items"]]
    assert pl.apply(rt, "kim", "reorder", {"list": "Shopping", "item": "Jam", "to": "top"})["ok"]
    assert texts() == ["Milk", "Jam", "Rye bread", "Eggs"]                # above the first item still to do
    assert pl.apply(rt, "kim", "reorder", {"list": "Shopping", "item": "Jam", "after": "Eggs"})["ok"] and texts()[-1] == "Jam"
    assert pl.apply(rt, "kim", "reorder", {"list": "Shopping", "item": "Jam", "before": "Rye bread"})["ok"]
    assert texts() == ["Milk", "Jam", "Rye bread", "Eggs"]
    assert pl.apply(rt, "kim", "reorder", {"list": "Shopping", "item": "Jam", "to": "bottom"})["ok"] and texts()[-1] == "Jam"
    assert pl.apply(rt, "kim", "reorder", {"list": "Shopping", "item": "Milk", "to": "top"})["error"] == "refused"
    for t in ("Eggs", "Jam"):
        pl.apply(rt, "kim", "remove", {"list": "Shopping", "items": [t]})
    assert pl.apply(rt, "kim", "tick", {"list": "Shopping", "items": ["Eggs"]})["error"] == "refused"
    assert pl.apply(rt, "kim", "move", {"name": "Shopping", "to": "personal"})["error"] == "refused"
    assert pl.apply(rt, "kim", "create", {"name": "shopping"})["error"] == "refused"
    assert oct(pl.path(env, "rivers").stat().st_mode & 0o777) == "0o600"
    assert pl.apply(rt, "kim", "delete", {"name": "Shopping"})["ok"] and pl.get(rt, "kim")["lists"] == []
    # Lists switched off: none at all; widgets off: only each person's own.
    api["call"]("PATCH", "/api/v2/households/rivers", {"addons": {"lists": False, "widgets": False}})
    assert pl.get(rt, "kim") is None
    assert households_api.person_addon(rt, "kim", "widgets") is False and households_api.person_addon(rt, "gary", "widgets")


def test_without_home_assistant_on_this_machine_it_counts_as_off(api):
    """12 Dec (a clean install without Home Assistant): Settings › Households showed "Home Assistant: lights and
    scenes" on, and Home a Lights card no agent could work. Now, while ~/.config/logos/home-assistant is missing, the
    first household's Home Assistant is off and cannot be turned on (said why), its lists are kept by Logos (prepared),
    and its agents' loaded definitions have the house off. What was chosen is kept for when it is set up."""
    from pathlib import Path
    from gateway import prepared_lists as pl
    rt, env = api["rt"], api["env"]
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "household"})      # writes the file
    ha = Path(env["XDG_CONFIG_HOME"]) / "logos" / "home-assistant"
    ha.unlink()
    first = next(x for x in api["call"]("GET", "/api/v2/households")[1]["households"] if x["id"] == "household")
    assert first["addons"]["house"] is False and first["lists_mode"] == "prepared"
    assert first["blocked"]["house"] == hh.NO_HA
    status, out = api["call"]("PATCH", "/api/v2/households/household", {"addons": {"house": True}})
    assert status == 400 and "not set up" in out["message"]
    assert hh.addons_of(hh.read(env), "household")["house"] is True               # as chosen, kept
    assert hh.addon_on(env, {}, "household", "house") is False
    assert pl.get(rt, "kim") == {"lists": [], "note": pl.NOTE, "prepared": True}
    loaded = lambda: {"role": "household", "house": {"enabled": True, "domains": ["light", "todo"]}}   # noqa: E731
    agent = loaded()
    hh.apply_addons(agent, env)
    assert agent["house"]["enabled"] is False
    ha.touch()
    agent = loaded()
    hh.apply_addons(agent, env)
    assert hh.addon_on(env, {}, "household", "house") is True and agent["house"]["enabled"] is True


def test_prepared_lists_are_deleted_and_edited_in_their_own_household_only(api):
    # 4 Dec: anyone in a household deletes its Logos-kept lists and edits an item's due date and notes; another
    # household's people never reach them, whatever name they send.
    from gateway import prepared_lists as pl
    from gateway.dashboard_api import housemates
    rt = api["rt"]
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    api["call"]("POST", "/api/v2/households", {"name": "The Hills"})
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "rivers"})
    api["call"]("PUT", "/api/v2/households/people/bela", {"household": "hills"})
    assert pl.apply(rt, "kim", "create", {"name": "Garden", "shared": True})["ok"]
    assert pl.apply(rt, "kim", "add", {"list": "Garden", "items": [{"item": "Seeds", "due": "2027-03-01", "details": "peas"}]})["ok"]
    assert pl.get(rt, "kim")["lists"][0]["items"] == [{"text": "Seeds", "due": "2027-03-01", "details": "peas", "done": False}]
    assert pl.apply(rt, "kim", "change", {"list": "Garden", "item": "Seeds", "due": "", "details": "beans"})["ok"]
    assert pl.get(rt, "kim")["lists"][0]["items"][0] == {"text": "Seeds", "due": "", "details": "beans", "done": False}
    # 9 Dec: a list renamed, its items as they were; not onto another list's name.
    assert pl.apply(rt, "kim", "create", {"name": "Jobs", "shared": True})["ok"]
    assert pl.apply(rt, "kim", "rename", {"name": "garden", "new_name": "Allotment"})["ok"]
    assert [(l["name"], len(l["items"])) for l in pl.get(rt, "kim")["lists"]] == [("Allotment", 1), ("Jobs", 0)]
    assert "already a list" in pl.apply(rt, "kim", "rename", {"name": "Jobs", "new_name": "allotment"})["message"]
    assert pl.apply(rt, "bela", "rename", {"name": "Allotment", "new_name": "Ours"})["error"] == "refused"
    assert pl.apply(rt, "kim", "rename", {"name": "Allotment", "new_name": "Garden"})["ok"]
    assert pl.apply(rt, "kim", "delete", {"name": "Jobs"})["ok"]
    # The Hills: none of the Rivers' lists, and nothing of theirs deleted or changed.
    assert pl.get(rt, "bela")["lists"] == []
    for action, args in (("delete", {"name": "Garden"}), ("change", {"list": "Garden", "item": "Seeds", "due": ""})):
        assert pl.apply(rt, "bela", action, args)["error"] == "refused"
    assert [l["name"] for l in pl.get(rt, "kim")["lists"]] == ["Garden"]
    # Who else sees a household list, by name, for the screen's words: nobody yet, then one more.
    assert housemates(rt, "kim") == []
    api["call"]("PUT", "/api/v2/households/people/bela", {"household": "rivers"})
    assert housemates(rt, "kim") == ["Sam"] and housemates(rt, "bela") == ["Kim"]
    assert pl.apply(rt, "bela", "delete", {"name": "garden"})["ok"] and pl.get(rt, "kim")["lists"] == []


def test_household_usernames_are_kept_for_household_agents(api):
    import gateway.auth.db as auth_db
    from gateway import people as pp
    assert "kept for Logos" in pp.check_new_person("household-rivers", "X", "", api["rt"], auth_db)


def test_the_page_says_when_the_file_cannot_be_read_and_changes_nothing(api):
    code, d = api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    assert code == 201, d
    hh.path(api["env"]).write_text("{not json")
    code, d = api["call"]("GET", "/api/v2/households")
    assert code == 200 and d["households"] == [] and d["walls"] and "cannot be read" in d["broken"]
    code, d = api["call"]("POST", "/api/v2/households", {"name": "The Lakes"})
    assert code == 400 and "cannot be read" in d["message"]
    assert hh.path(api["env"]).read_text() == "{not json"


# ── 7 Dec, from the review: a move restarts the household agents, lets go of chat ids set by hand, one writer ──

def _server(api, name="home.test"):
    """A chat server set up here: its settings file names the server (gateway/matrix_host.settings_file)."""
    from gateway import matrix_host
    f = matrix_host.settings_file(api["env"])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"MATRIX_SERVER_NAME={name}\nMATRIX_REGISTRATION_TOKEN=t\n")
    assert hh._matrix_settings(api["env"]) == f                         # the copy kept in households.py agrees


def _allowed(api, ids):
    import yaml
    (api["rt"].repo / "agents" / "household.local.yaml").write_text(yaml.safe_dump({"matrix": {"allowed_users": ids}}))


def test_a_move_restarts_the_household_agents_that_run(api):
    call, rt = api["call"], api["rt"]
    call("POST", "/api/v2/households", {"name": "The Rivers"})
    rt.ups.clear()
    code, d = call("PUT", "/api/v2/households/people/bela", {"household": "rivers"})
    assert code == 200 and rt.ups == [] and d["notes"] == []            # the one they left is stopped: left stopped
    call("PUT", "/api/v2/households/people/bela", {"household": "household"})
    rt.phases_["household"] = "Ready"
    rt.ups.clear()
    call("PUT", "/api/v2/households/people/bela", {"household": "rivers"})
    assert rt.ups == ["household"] and "bela" not in rt.load("household")["owners"]    # it lets go of them now
    rt.ups.clear()
    call("PUT", "/api/v2/households/people/bela", {"household": "rivers"})             # there already: nobody's people changed
    call("PUT", "/api/v2/households/people/gary", {"household": "household"})          # where its owners placed them anyway
    assert rt.ups == []
    call("PUT", "/api/v2/households/people/bela", {"household": "household"})          # back: it takes them in again
    assert rt.ups == ["household"] and "bela" in rt.load("household")["owners"]


def test_a_move_takes_their_agent_out_of_the_old_households_permissions(api):
    # 7 Dec: in the new household they are bound by its table; what the old admin lowered leaves the old one.
    from gateway import permission_table as pt
    call, rt = api["call"], api["rt"]
    call("POST", "/api/v2/households", {"name": "The Rivers"})
    pt.save(rt.env, "household", {"agents": {"gary": {"email.read": "none"}, "household": {"email.send": "none"}}, "log": []})
    code, d = call("PUT", "/api/v2/households/people/gary", {"household": "rivers"})
    assert code == 200 and any("1 permission lowered" in n for n in d["notes"]), d["notes"]
    table = pt.load(rt.env, "household")
    assert table["agents"] == {"household": {"email.send": "none"}}                 # the household's own agent stays
    assert table["log"][-1]["agent"] == "gary" and table["log"][-1]["left"] == "rivers" and table["log"][-1]["by"] == "gary"
    code, d = call("PUT", "/api/v2/households/people/gary", {"household": "household"})     # back: nothing comes back
    assert code == 200 and not any("lowered" in n for n in d["notes"])
    assert "gary" not in pt.load(rt.env, "household")["agents"]


def test_someone_set_up_by_hand_leaves_the_allowed_users_when_moved(api):
    # Gary and Béla were set up by hand: no definition of theirs says their chat id. It is @username:server.
    call, rt = api["call"], api["rt"]
    _server(api)
    _allowed(api, ["@gary:home.test", "@Bela:home.test"])
    call("POST", "/api/v2/households", {"name": "The Rivers"})
    assert rt.load("household")["matrix"]["allowed_users"] == ["@gary:home.test", "@Bela:home.test"]
    code, d = call("PUT", "/api/v2/households/people/bela", {"household": "rivers"})
    assert code == 200 and d["notes"] == []
    assert rt.load("household")["matrix"]["allowed_users"] == ["@gary:home.test"]
    call("PUT", "/api/v2/households/people/bela", {"household": "household"})           # back: as the file has them
    assert rt.load("household")["matrix"]["allowed_users"] == ["@gary:home.test", "@Bela:home.test"]
    call("PUT", "/api/v2/households/people/kim", {"household": "household"})            # someone new to it: by username
    assert rt.load("household")["matrix"]["allowed_users"] == ["@gary:home.test", "@Bela:home.test", "@kim:home.test"]


def test_an_id_logos_cannot_tell_is_theirs_is_said_to_whoever_moved_them(api):
    call, rt = api["call"], api["rt"]
    _server(api)
    _allowed(api, ["@gary:home.test", "@b.kovacs:home.test"])           # written by hand, not their username
    call("POST", "/api/v2/households", {"name": "The Rivers"})
    code, d = call("PUT", "/api/v2/households/people/bela", {"household": "rivers"})
    assert code == 200 and len(d["notes"]) == 1
    assert "Sam’s Matrix ID could not be found" in d["notes"][0] and "agents/household.local.yaml" in d["notes"][0]
    assert rt.load("household")["matrix"]["allowed_users"] == ["@gary:home.test", "@b.kovacs:home.test"]   # never guessed
    # Someone who had no chat with it, beside ids that are all somebody else's: nothing to say.
    _allowed(api, ["@gary:home.test"])
    call("PUT", "/api/v2/households/people/bela", {"household": "household"})
    assert call("PUT", "/api/v2/households/people/bela", {"household": "rivers"})[1]["notes"] == []


def test_without_a_chat_server_the_list_is_left_as_it_is(api):
    call, rt = api["call"], api["rt"]
    _allowed(api, ["@gary:home.test", "@bela:home.test"])               # no settings file: nobody's id can be made
    call("POST", "/api/v2/households", {"name": "The Rivers"})
    code, d = call("PUT", "/api/v2/households/people/bela", {"household": "rivers"})
    assert rt.load("household")["matrix"]["allowed_users"] == ["@gary:home.test", "@bela:home.test"]
    assert len(d["notes"]) == 1                                         # and whoever moved them is told to look
    house = {"role": "household", "owners": ["gary", "bela"], "matrix": {"allowed_users": ["@gary:x", "@bela:x"]}}
    hh.fit_owners(house, api["env"], matrix_id=lambda u: f"@{u}:x")     # a caller with the chat server at hand
    assert house["owners"] == ["gary"] and house["matrix"]["allowed_users"] == ["@gary:x"]

    def down(username):
        raise OSError("the chat server cannot be asked")
    house = {"role": "household", "owners": ["gary", "bela"], "matrix": {"allowed_users": ["@gary:x", "@bela:x"]}}
    hh.fit_owners(house, api["env"], matrix_id=down)
    assert house["owners"] == ["gary"] and house["matrix"]["allowed_users"] == ["@gary:x", "@bela:x"]


def test_one_writer_of_the_file_at_a_time(env):
    import threading
    order = []
    inside = threading.Event()

    def other():
        inside.wait(5)
        with hh.locked(env):
            order.append("other")
    t = threading.Thread(target=other)
    t.start()
    with hh.locked(env):
        inside.set()
        t.join(0.3)
        assert t.is_alive() and order == []                             # it waits for the one that holds it
        order.append("first")
    t.join(5)
    assert order == ["first", "other"] and hh.path(env).with_suffix(".lock").exists()
    assert not hh.broken(env) and hh.read(env) is None                  # the lock's file is not the households file


def test_setting_up_an_agent_does_not_put_back_what_changed_meanwhile(api):
    import gateway.auth.db as auth_db
    from gateway import household_agents as ha
    rt, env = api["rt"], api["env"]
    add_kim(api)
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "rivers"})

    class SlowCalendar(FakeCalendar):
        def running(self):                                              # while it is asked, an admin renames and moves
            if not self.ups and not getattr(self, "done", False):
                self.done = True
                with hh.locked(env):
                    data = hh.read(env)
                    hh.rename(data, "rivers", "Rivers Two")
                    hh.move(data, "bela", "rivers")
                    hh.write(env, data)
            return True
    mx = FakeMatrix()
    mx.taken |= {"kim"}
    steps = ha.set_up(rt, env, "rivers", auth_db, matrix=mx, calendar=SlowCalendar())
    assert steps[0]["state"] == "ok", steps
    data = hh.read(env)
    rivers = hh.find(data, "rivers")
    assert rivers["agent"] == "household-rivers" and rivers["name"] == "Rivers Two" and data["people"]["bela"] == "rivers"


def test_an_account_kept_with_capitals_is_moved_and_made_admin_like_any_other(api):
    import gateway.auth.db as auth_db
    call = api["call"]
    auth_db.create_user("gr@example.org", "Greta", "x", display_name="Greta")           # made outside People
    code, d = call("GET", "/api/v2/households")
    assert [p["username"] for p in d["outside"]] == ["greta", "kim"]
    call("POST", "/api/v2/households", {"name": "The Rivers"})
    code, d = call("PUT", "/api/v2/households/people/Greta", {"household": "rivers"})
    assert code == 200, d
    rivers = next(h for h in d["households"] if h["id"] == "rivers")
    assert rivers["members"] == [{"username": "greta", "display_name": "Greta", "household_admin": False}]
    assert [p["username"] for p in d["outside"]] == ["kim"]
    code, d = call("PUT", "/api/v2/households/rivers/admins/Greta", {"on": True})
    assert code == 200 and next(h for h in d["households"] if h["id"] == "rivers")["admins"] == ["greta"]
