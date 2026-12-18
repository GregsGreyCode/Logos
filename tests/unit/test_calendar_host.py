"""gateway/calendar_host.py: the household's own calendar server (story C1)."""
import configparser
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_calendar_host_test", REPO / "gateway" / "calendar_host.py")
ch = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ch
spec.loader.exec_module(ch)


def parse(text):
    cp = configparser.RawConfigParser()
    cp.read_string(text)
    return cp


def test_server_settings_are_private_and_hashed():
    cp = parse(ch.radicale_config())
    assert cp["auth"]["type"] == "htpasswd"
    assert cp["auth"]["htpasswd_encryption"] == "bcrypt"
    assert cp["rights"]["type"] == "from_file"
    assert cp["web"]["type"] == "none"                     # no web UI to attack
    assert cp["logging"]["mask_passwords"] == "True"
    assert "git" in cp["storage"]["hook"] and "%(user)s" in cp["storage"]["hook"]


def test_rights_only_ever_name_the_signed_in_user():
    cp = parse(ch.RIGHTS)
    assert list(cp.sections()) == ["service", "root", "principal", "others", "calendars"]
    assert cp["others"]["permissions"] == "r"                       # the household's people's: read only, and a copy with private events stripped
    assert cp["root"]["permissions"] == "R"
    # Every rule that grants anything below the top level is scoped to {user}, so no one can
    # reach another person's calendars or the shared one by its real path.
    for name in ("principal", "others", "calendars"):
        assert cp[name]["collection"].startswith("{user}")


def test_calendar_props():
    props = json.loads(ch.calendar_props("Béla", "#1565c0"))
    assert props["tag"] == "VCALENDAR"
    assert props["D:displayname"] == "Béla"
    assert "VEVENT" in props["C:supported-calendar-component-set"]


class FakeRuntime:
    env = {}

    def __init__(self):
        self.runner = self

    def run(self, cmd, *, input=None, check=True):
        return ""


@pytest.mark.parametrize("bad", ["Gary", "g", "household", "../x", "a b", "x" * 40])
def test_add_person_refuses_unusable_names(bad):
    with pytest.raises(ch.CalendarError):
        ch.CalendarHost(FakeRuntime()).add_person(bad)


def test_password_file_is_under_config(tmp_path):
    assert ch.password_file({"XDG_CONFIG_HOME": str(tmp_path)}, "gary") == tmp_path / "logos" / "calendar-gary-password"


def test_what_each_agent_sees():
    people = ["bela", "gary"]
    gary = ch.calendars_for({"name": "gary", "calendar": {"enabled": True, "person": "gary"}}, people)
    assert gary["full"]["personal"]["path"] == "/gary/personal/"
    assert gary["full"]["household"]["path"] == "/household/calendar/"
    assert gary["busy"] == {}
    # The other person's calendar: seen in full, never changed (it is not in "full")
    agents = {"bela": {"display_name": "Béla's agent", "calendar": {"person": "bela"}}}
    gary = ch.calendars_for({"name": "gary", "calendar": {"enabled": True, "person": "gary"}}, people, agents)
    assert gary["read"] == {"bela": {"path": "/bela/personal/", "label": "Béla"}}
    assert "bela" not in gary["full"]
    house = ch.calendars_for({"name": "household", "calendar": {"enabled": True,
                                                                "free_busy": {"gary": "Gary", "bela": "Béla"}}}, people)
    assert list(house["full"]) == ["household", "other", "birthdays", "anniversaries"]   # no one's personal calendar in full
    assert gary["full"]["other"]["path"] == "/household/other/"      # Other: shared, like Household
    assert house["read"] == {} and house["busy"]["bela"] == {"paths": ["/bela/personal/"], "label": "Béla"}   # no role: busy
    house = ch.calendars_for({"name": "household", "role": "household", "calendar": {"enabled": True,
                                                                                    "free_busy": {"gary": "Gary", "bela": "Béla"}}}, people)
    assert set(house["read"]) == {"gary", "bela"} and house["busy"] == {}
    with pytest.raises(ch.CalendarError):
        ch.calendars_for({"name": "x", "calendar": {"enabled": True, "person": "nobody"}}, people)


def test_service_config_and_rights():
    cfg = ch.service_config({"gary": {"timezone": "Europe/London", "calendar": {"enabled": True, "person": "gary"}}},
                            {"gary": "tok"}, ["gary"], "pw")
    assert cfg["radicale"] == "http://logos-calendar:5232" and cfg["user"] == "logos-service"
    assert cfg["agents"]["gary"]["token"] == "tok"
    rights = parse(ch.RIGHTS)
    assert rights["service"]["user"] == "logos-service"
    assert "W" not in rights["service"]["permissions"]              # cannot create or delete calendars
    with pytest.raises(ch.CalendarError):
        ch.CalendarHost(FakeRuntime()).add_person("logos-service")


def test_people_get_read_only_reader_keys():
    agents = {"gary": {"display_name": "Gary's agent", "calendar": {"enabled": True, "person": "gary"}, "timezone": "Europe/London"},
              "bela": {"display_name": "Béla's agent", "calendar": {"enabled": True, "person": "bela"}}}
    cfg = ch.service_config(agents, {"gary": "tg", "bela": "tb"}, ["bela", "gary"], "pw", {"gary": "rg", "nobody": "x"})
    reader = cfg["agents"]["person:gary"]
    assert reader["token"] == "rg" and reader["read_only"] is True and reader["busy"] == {}
    assert reader["timezone"] == "Europe/London"
    assert {k: v["path"] for k, v in reader["full"].items()} == {
        "personal": "/gary/personal/", "household": "/household/calendar/", "other": "/household/other/",
        "birthdays": "/household/birthdays/", "anniversaries": "/household/anniversaries/", "bela": "/bela/personal/"}
    assert reader["full"]["bela"]["label"] == "Béla"
    assert "person:nobody" not in cfg["agents"]                      # only people with a calendar account
    assert "read_only" not in cfg["agents"]["gary"]                  # the agents keep what they had


def test_household_and_other_are_the_households_alone():
    # Gary and Béla are the household; Sam was added from the dashboard but is not a member.
    agents = {"gary": {"calendar": {"enabled": True, "person": "gary"}},
              "sam": {"calendar": {"enabled": True, "person": "sam"}},
              "household": {"role": "household", "owners": ["gary", "bela"],
                            "calendar": {"enabled": True, "free_busy": {"gary": "Gary"}}}}
    people = ["bela", "gary", "sam"]
    assert ch.household_people(agents) == ["bela", "gary"]
    assert "other" in ch.calendars_for(agents["gary"], people, agents, ["bela", "gary"])["full"]
    assert "other" in ch.calendars_for(agents["household"], people, agents, ["bela", "gary"])["full"]
    assert list(ch.calendars_for(agents["sam"], people, agents, ["bela", "gary"])["full"]) == ["personal"]
    cfg = ch.service_config(agents, {"gary": "tg", "sam": "ts", "household": "th"}, people, "pw",
                            {"gary": "rg", "bela": "rb", "sam": "rs"})
    seen = {n: "other" in a["full"] for n, a in cfg["agents"].items()}
    assert seen == {n: "household" in a["full"] for n, a in cfg["agents"].items()}
    assert seen == {n: "birthdays" in a["full"] for n, a in cfg["agents"].items()}     # F53: Birthdays the same way
    assert seen == {"gary": True, "household": True, "sam": False,
                    "person:gary": True, "person:bela": True, "person:sam": False}
    # No household agent at all: everyone is the household, as before.
    assert ch.household_people({"gary": agents["gary"]}) is None
    assert "other" in ch.calendars_for(agents["sam"], people, agents, None)["full"]


def test_people_may_change_their_households_calendars_themselves_but_their_agents_may_not():
    # 30 Nov: Béla (one household with Gary) may write in Gary's calendar from the Calendar screen, with her
    # own editor key. Sam, not in the household, may not, and no one may write in Sam's. The agents keep read only.
    agents = {"gary": {"calendar": {"enabled": True, "person": "gary"}},
              "bela": {"display_name": "Béla's agent", "calendar": {"enabled": True, "person": "bela"}},
              "household": {"role": "household", "owners": ["gary", "bela"], "calendar": {"enabled": True}}}
    people = ["bela", "gary", "sam"]
    cfg = ch.service_config(agents, {"gary": "tg", "bela": "tb", "household": "th"}, people, "pw",
                            {"bela": "rb"}, None, {"bela": "eb", "sam": "es", "nobody": "x"})
    bela = cfg["agents"]["edit:bela"]
    assert bela["token"] == "eb" and "read_only" not in bela
    assert set(bela["full"]) == {"personal", "household", "other", "birthdays", "anniversaries", "gary"}
    assert bela["full"]["gary"]["path"] == "/gary/personal/" and bela["read"] == {}      # Sam's: not even seen
    sam = cfg["agents"]["edit:sam"]
    assert set(sam["full"]) == {"personal"} and sam["read"] == {}                          # nothing of ours
    assert "edit:nobody" not in cfg["agents"]
    assert "gary" in cfg["agents"]["bela"]["read"] and "gary" not in cfg["agents"]["bela"]["full"]   # her agent: never
    assert cfg["agents"]["person:bela"]["read_only"] is True


def test_no_one_outside_the_household_sees_any_of_its_calendars_nor_is_seen():
    # 30 Nov: someone outside the household (Sam, added from the dashboard) sees none of the household's
    # calendars, not even busy times, through the dashboard, their agent or their phone; the household's don't see Sam's.
    agents = {"gary": {"calendar": {"enabled": True, "person": "gary"}},
              "bela": {"calendar": {"enabled": True, "person": "bela"}},
              "sam": {"calendar": {"enabled": True, "person": "sam", "free_busy": {"gary": "Gary"}}},
              "household": {"role": "household", "owners": ["gary", "bela"],
                            "calendar": {"enabled": True, "free_busy": {"gary": "Gary", "sam": "Sam"}}},
              "helper": {"owners": ["gary", "sam"], "calendar": {"enabled": True, "free_busy": {"bela": "Béla"}}}}
    people, hh = ["bela", "gary", "sam"], ["bela", "gary"]
    cfg = ch.service_config(agents, {n: "t" + n for n in agents}, people, "pw",
                            {p: "r" + p for p in people}, hh, {p: "e" + p for p in people})
    a = cfg["agents"]
    paths = lambda v: {c["path"] for k in ("full", "read") for c in v[k].values()} | {p for c in v["busy"].values() for p in c["paths"]}
    for key in ("sam", "person:sam", "edit:sam", "helper"):
        assert not {"/gary/personal/", "/bela/personal/"} & paths(a[key]), key
        assert not {"/household/calendar/", "/household/other/", "/household/birthdays/"} & paths(a[key]), key
    for key in ("gary", "bela", "household", "person:gary", "edit:bela"):
        assert "/sam/personal/" not in paths(a[key]), key
    assert set(a["gary"]["read"]) == {"bela"} and set(a["person:bela"]["full"]) >= {"gary"}
    assert set(a["household"]["read"]) == {"gary"} and a["household"]["busy"] == {}


def test_energy_budget_people_follow_the_household_walls():
    # F52: whose budget an event counts against: each person's own calendar and their own household's Household and
    # Other; someone in another household (F50) or in none shares nothing with them.
    agents = {"alex": {"timezone": "Europe/Paris", "display_name": "Alex's agent", "calendar": {"enabled": True, "person": "alex"}},
              "sam": {"calendar": {"enabled": True, "person": "sam"}},
              "zed": {"calendar": {"enabled": True, "person": "zed"}}}
    people = ["alex", "sam", "zed", "lone"]
    cfg = ch.service_config(agents, {n: "t" + n for n in agents}, people, "pw", {},
                            {"alex": "household", "sam": "household", "zed": "b2"}, {})
    p = cfg["people"]
    assert p["alex"] == {"label": "Alex", "timezone": "Europe/Paris", "own": "/alex/personal/",
                         "shared": ["/household/calendar/"]}
    assert p["sam"]["shared"] == p["alex"]["shared"]
    assert p["zed"]["shared"] == ["/household-b2/calendar/"]
    assert p["lone"]["shared"] == []


def test_phones_outside_the_household_get_no_view_links(tmp_path):
    import json, subprocess, sys
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "service-password").write_text("pw\n")
    (etc / "users").write_text("logos-service:$2b$04$x\ngary:$2b$12$g\nbela:$2b$12$b\nsam:$2b$12$s\n")
    coll = tmp_path / "collections" / "collection-root"
    for p in ("gary", "bela", "sam"):
        (coll / p / "personal").mkdir(parents=True)
    (coll / "sam" / "view-gary").symlink_to("../gary/personal")          # made before the rule: taken away
    req = {"config": "", "rights": "", "gitignore": "", "busyview": ch.BUSYVIEW_FILE.read_text(), "service": "logos-service", "shared_props": ch.calendar_props("Household", "#2e7d32"),
           "other_props": ch.calendar_props("Other", "#eab308"), "birthdays_props": ch.calendar_props("Birthdays", ch.BIRTHDAYS_COLOUR),
           "add": None, "members": ["bela", "gary"]}
    out = subprocess.run([sys.executable, "-c", ch.SETUP, str(tmp_path)], input=json.dumps(req), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    links = lambda p: sorted(x.name for x in (coll / p).iterdir() if x.name.startswith("view-"))
    assert links("gary") == ["view-bela"] and links("bela") == ["view-gary"] and links("sam") == []


def test_the_service_runs_for_the_people_before_any_agent_is_up(tmp_path, monkeypatch):
    """13 Dec, fresh install: `scripts/logos-calendar up` left the agents' service off until the first agent's `up`, so
    the Calendar page and the energy budget had nothing to read."""
    started = []

    class Runner:
        def run(self, argv, *, input=None, text=True):
            return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        def http(self, url, timeout=3):
            return b"ok"

        def sleep(self, s):
            pass

    class RT(FakeRuntime):
        def __init__(self):
            self.runner = Runner()

        def run(self, cmd, *, input=None, check=True):
            if cmd[:3] == ["docker", "run", "-d"]:
                started.append(cmd)
            return ""

        def defined(self):
            return ["household"]

        def load(self, name):
            return {"name": name, "role": "household", "owners": ["alex"], "calendar": {"enabled": True}}

        def secret(self, name, key):
            return ""                                        # not up yet: no token

    rt = RT()
    rt.env = {"XDG_CONFIG_HOME": str(tmp_path), "LOGOS_HOME": str(tmp_path)}
    host = ch.CalendarHost(rt)
    monkeypatch.setattr(host, "_service_password", "pw", raising=False)
    monkeypatch.setattr(host, "bind_address", lambda: "172.17.0.1")
    monkeypatch.setattr(host, "homes", lambda agents=None: None)
    assert host._up_service(["alex"]) is True and started
    assert host._up_service([]) is False                     # no one at all: nothing to serve


def test_editor_keys_are_kept_beside_the_reader_keys_and_purged_with_them(tmp_path):
    rt = FakeRuntime()
    rt.env = {"XDG_CONFIG_HOME": str(tmp_path)}
    host = ch.CalendarHost(rt)
    readers, editors = host.reader_tokens(["bela"]), host.reader_tokens(["bela"], ch.EDITOR)
    assert readers["bela"] != editors["bela"]
    assert host.reader_token("bela") == readers["bela"] and host.reader_token("bela", ch.EDITOR) == editors["bela"]
    assert host.reader_tokens(["bela"], ch.EDITOR) == editors                     # made once
    assert oct(ch.readers_file(rt.env).stat().st_mode & 0o777) == "0o600"


def test_birthdays_is_a_shared_pink_calendar_like_other():
    # F53: the household's Birthdays calendar, beside Household and Other
    gary = ch.calendars_for({"name": "gary", "calendar": {"enabled": True, "person": "gary"}}, ["gary"])
    assert gary["full"]["birthdays"]["path"] == "/household/birthdays/"
    assert "add_birthday" in gary["full"]["birthdays"]["label"]          # the agent reads how it is changed
    assert ch.BIRTHDAYS_COLOUR == "#ec4899"
    # Anniversaries (30 Nov): the same, violet, with its own tools
    assert gary["full"]["anniversaries"]["path"] == "/household/anniversaries/"
    assert "add_anniversary" in gary["full"]["anniversaries"]["label"]
    assert ch.ANNIVERSARIES_COLOUR == "#8b5cf6"


def test_setup_makes_birthdays_and_links_it_only_into_members_accounts(tmp_path):
    # The setup script itself, run here on a folder (no Radicale image): the service already has its fast hash,
    # so no bcrypt is needed.
    import json, subprocess, sys
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "service-password").write_text("pw\n")
    (etc / "users").write_text("logos-service:$2b$04$x\ngary:$2b$12$g\nbela:$2b$12$b\nsam:$2b$12$s\n")
    req = {"config": "", "rights": "", "gitignore": "", "busyview": ch.BUSYVIEW_FILE.read_text(), "service": "logos-service",
           "shared_props": ch.calendar_props("Household", "#2e7d32"), "other_props": ch.calendar_props("Other", "#eab308"),
           "birthdays_props": ch.calendar_props("Birthdays", ch.BIRTHDAYS_COLOUR),
           "anniversaries_props": ch.calendar_props("Anniversaries", ch.ANNIVERSARIES_COLOUR), "add": None, "members": ["bela", "gary"]}

    def run():
        subprocess.run([sys.executable, "-c", ch.SETUP, str(tmp_path)], input=json.dumps(req),
                       capture_output=True, text=True, check=True)
    run()
    top = tmp_path / "collections" / "collection-root"
    props = json.loads((top / "household" / "birthdays" / ".Radicale.props").read_text())
    assert props["D:displayname"] == "Birthdays" and props["ICAL:calendar-color"] == "#ec4899"
    assert (top / "gary" / "birthdays").is_symlink() and (top / "bela" / "birthdays").is_symlink()
    assert not (top / "sam" / "birthdays").exists()                    # not a member: not linked in
    assert str((top / "gary" / "birthdays").readlink()) == "../household/birthdays"
    props = json.loads((top / "household" / "anniversaries" / ".Radicale.props").read_text())
    assert props["D:displayname"] == "Anniversaries" and props["ICAL:calendar-color"] == "#8b5cf6"
    assert str((top / "bela" / "anniversaries").readlink()) == "../household/anniversaries"
    assert not (top / "sam" / "anniversaries").exists()
    req["members"] = ["gary"]                                           # Béla leaves the household: taken away
    run()
    assert not (top / "bela" / "birthdays").exists() and (top / "gary" / "birthdays").is_symlink()
    assert not (top / "bela" / "anniversaries").exists() and (top / "gary" / "anniversaries").is_symlink()


def test_a_person_is_named_by_their_login_never_their_agents_own_name(monkeypatch):
    # 2 Dec: the agents are called Juno and Luna now; the calendar and "who goes" say Gary and Béla.
    import gateway.auth.db as auth_db
    named = {"bela": {"display_name": "Béla"}}
    monkeypatch.setattr(auth_db, "_DB_PATH", Path("/nowhere/auth.db"))
    monkeypatch.setattr(auth_db, "get_user_by_username", lambda u: named.get(u))
    agents = {"bela": {"display_name": "Luna", "calendar": {"person": "bela"}},
              "gary": {"display_name": "Juno", "calendar": {"person": "gary"}},
              "sam": {"display_name": "Sam's agent", "calendar": {"person": "sam"}}}
    assert ch.person_label("bela", agents) == "Béla"
    assert ch.person_label("gary", agents) == "Gary"          # no login name: the username, never "Juno"
    assert ch.person_label("sam", agents) == "Sam"


def test_without_the_gateway_the_login_name_is_read_from_the_auth_db(monkeypatch, tmp_path):
    import sqlite3
    import gateway.auth.db as auth_db
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    monkeypatch.setenv("LOGOS_HOME", str(tmp_path))
    with sqlite3.connect(tmp_path / "auth.db") as c:
        c.execute("CREATE TABLE users (username TEXT, display_name TEXT)")
        c.execute("INSERT INTO users VALUES ('bela', 'Béla')")
    assert ch.person_label("bela", {"bela": {"display_name": "Luna", "calendar": {"person": "bela"}}}) == "Béla"


EXTRA_AGENTS = {"alex": {"display_name": "Alex's agent", "calendar": {"enabled": True, "person": "alex"}},
                "robin": {"display_name": "Robin's agent", "calendar": {"enabled": True, "person": "robin"}},
                "household": {"role": "household", "owners": ["alex", "robin"],
                              "calendar": {"enabled": True, "free_busy": {"alex": "Alex", "robin": "Robin"}}}}


def test_a_persons_further_calendar_is_theirs_and_seen_only_by_those_it_names():
    # 3 Dec: a private calendar of Alex's own, which Robin also sees. Alex and Alex's agent see and change it; Robin
    # sees it on the Calendar screen and Home and never changes it; Robin's agent, the household agent and Sam: nothing.
    people = ["alex", "robin", "sam"]
    extras = ch.clean_extras({"alex": [{"key": "training", "name": "Training", "colour": "#0ea5e9", "seen_by": ["robin", "nobody", "alex"]}]}, people)
    assert extras == {"alex": [{"key": "training", "name": "Training", "colour": "#0ea5e9", "seen_by": ["robin"], "shared_with": [], "agents_too": []}]}
    toks = {"alex": "ta", "robin": "tr", "household": "th"}
    keys = {p: "k" + p for p in people}
    cfg = ch.service_config(EXTRA_AGENTS, toks, people, "pw", keys, None, keys, extras)["agents"]
    path = "/alex/training/"
    own = cfg["alex"]["full"]["training"]
    assert own["path"] == path and own["extra"] is True and own["label"].startswith("Training (")
    assert cfg["edit:alex"]["full"]["training"]["path"] == path and cfg["edit:alex"]["full"]["training"]["label"] == "Training"
    assert cfg["person:alex"]["full"]["training"]["path"] == path
    # Robin: seen, never changed (an editor key's "read" is refused every change by the service)
    assert cfg["person:robin"]["full"]["training"]["path"] == path and cfg["person:robin"]["read_only"] is True
    assert "training" not in cfg["edit:robin"]["full"] and cfg["edit:robin"]["read"]["training"]["path"] == path
    # no one else: not Robin's agent, not the household agent, not Sam; and it is no one's busy time
    for who in ("robin", "household", "person:sam", "edit:sam"):
        assert path not in json.dumps(cfg[who]), who
    # with no file nothing changes
    assert ch.service_config(EXTRA_AGENTS, toks, people, "pw", keys, None, keys) == \
        ch.service_config(EXTRA_AGENTS, toks, people, "pw", keys, None, keys, {})
    # it counts in no one's energy budget
    assert path not in json.dumps(ch.service_config(EXTRA_AGENTS, toks, people, "pw", keys, None, keys, extras)["people"])


@pytest.mark.parametrize("bad", [
    {"nobody": [{"key": "x1", "name": "X"}]},                       # no account
    {"alex": [{"key": "personal", "name": "X"}]},                   # another calendar's key
    {"alex": [{"key": "household", "name": "X"}]},
    {"alex": [{"key": "robin", "name": "X"}]},                      # a person's name: theirs is listed under it
    {"alex": [{"key": "view-robin", "name": "X"}]},
    {"alex": [{"key": "../robin/personal", "name": "X"}]},          # never a path
    {"alex": [{"key": "ok", "name": "  "}]},                        # no name
    {"alex": "nope"}, ["alex"], None,
])
def test_further_calendars_that_cannot_be_used_are_left_out(bad):
    assert ch.clean_extras(bad, ["alex", "robin"]) == {}


def test_two_people_cannot_have_the_same_key_and_a_bad_colour_gets_the_usual_one():
    out = ch.clean_extras({"alex": [{"key": "training", "name": "A", "colour": "red"}],
                           "robin": [{"key": "training", "name": "B"}]}, ["alex", "robin"])
    assert list(out) == ["alex"] and out["alex"][0]["colour"] == ch.EXTRA_COLOUR


def test_setup_makes_a_further_calendar_in_its_owners_account_only(tmp_path):
    import subprocess
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "service-password").write_text("pw\n")
    (etc / "users").write_text("logos-service:$2b$04$x\nalex:$2b$12$a\nrobin:$2b$12$r\n")
    req = {"config": "", "rights": "", "gitignore": "", "busyview": ch.BUSYVIEW_FILE.read_text(), "service": "logos-service",
           "shared_props": ch.calendar_props("Household", "#2e7d32"), "add": None, "members": ["alex", "robin"],
           "extras": [{"owner": "alex", "key": "training", "props": ch.calendar_props("Training", "#0ea5e9")},
                      {"owner": "nobody", "key": "x1", "props": "{}"},
                      {"owner": "alex", "key": "../robin/evil", "props": "{}"},
                      {"owner": "robin", "key": "personal", "props": "{}"}]}
    for _ in range(2):                                    # again: nothing is made twice or overwritten
        subprocess.run([sys.executable, "-c", ch.SETUP, str(tmp_path)], input=json.dumps(req),
                       capture_output=True, text=True, check=True)
    top = tmp_path / "collections" / "collection-root"
    props = json.loads((top / "alex" / "training" / ".Radicale.props").read_text())
    assert props["D:displayname"] == "Training" and props["ICAL:calendar-color"] == "#0ea5e9"
    assert not (top / "robin" / "training").exists() and not (top / "robin" / "view-alex" / "training").exists()
    assert not (top / "nobody").exists() and not (top / "robin" / "evil").exists()
    assert not (top / "robin" / "personal").exists()      # an account's own calendar is never made from this list


def test_an_event_type_shared_with_someone_is_theirs_to_see_and_change_and_no_agents_but_the_owners():
    # 3 Dec: an event type made on the Calendar screen names the people who have access.
    people = ["alex", "robin", "sam"]
    extras = ch.clean_extras({"alex": [{"key": "trips-ab12", "name": "Trips", "shared_with": ["robin", "alex", "nobody"],
                                        "seen_by": ["robin"]}]}, people)
    assert extras["alex"][0]["shared_with"] == ["robin"] and extras["alex"][0]["seen_by"] == []
    toks = {"alex": "ta", "robin": "tr", "household": "th"}
    keys = {p: "k" + p for p in people}
    cfg = ch.service_config(EXTRA_AGENTS, toks, people, "pw", keys, None, keys, extras)["agents"]
    path = "/alex/trips-ab12/"
    for who in ("edit:alex", "edit:robin", "person:alex", "person:robin", "alex"):
        assert cfg[who]["full"]["trips-ab12"]["path"] == path, who
    assert cfg["edit:robin"]["full"]["trips-ab12"]["owner"] == "alex" and "trips-ab12" not in cfg["edit:robin"]["read"]
    for who in ("robin", "household", "person:sam", "edit:sam"):          # Robin's agent, the household agent, Sam: nothing
        assert path not in json.dumps(cfg[who]), who
    assert ch.shared_extras("sam", extras) == {} and list(ch.shared_extras("robin", extras)) == ["trips-ab12"]


class _TypesHost(ch.CalendarHost):
    """The host with its machine parts taken out: the file is real, nothing is started."""
    def __init__(self, env):
        self.rt = type("RT", (), {"env": env})()
        self.ups = 0
    def people(self): return ["alex", "robin", "sam"]
    def agents(self): return EXTRA_AGENTS
    def homes(self, agents=None): return ["alex", "robin"]
    def up(self): self.ups += 1; return True


def test_event_types_are_added_changed_listed_and_removed_in_the_file(tmp_path):
    host = _TypesHost({"XDG_CONFIG_HOME": str(tmp_path)})
    assert host.types_for("alex") == {"types": [], "people": [{"username": "alex", "name": "Alex", "agent": True}, {"username": "robin", "name": "Robin", "agent": True}]}
    key = host.new_key("Été à Rome!")
    assert key[:-4] == "t-rome-" and len(key) == 11 and ch.NAME_RE.match(key)
    assert host.new_key("123") .startswith("type-") and host.new_key("") .startswith("type-")
    host.add_calendar("alex", key, "Trips", colour="#00aa55", shared_with=["robin"])
    assert oct(ch.extras_file(host.rt.env).stat().st_mode & 0o777) == "0o600" and host.ups == 1
    mine = host.types_for("alex")["types"]
    assert mine == [{"key": key, "name": "Trips", "colour": "#00aa55", "owner": "alex", "mine": True, "shared_with": ["robin"], "agents_too": []}]
    theirs = host.types_for("robin")["types"]
    assert theirs[0]["mine"] is False and theirs[0]["owner"] == "alex" and host.types_for("sam")["types"] == []
    # renamed: its colour and who has access stay unless given
    host.add_calendar("alex", key, "Travel")
    assert host.types_for("alex")["types"][0] == {**mine[0], "name": "Travel"}
    host.add_calendar("alex", key, "Travel", shared_with=[])
    assert host.types_for("alex")["types"][0]["shared_with"] == [] and host.types_for("robin")["types"] == []
    with pytest.raises(ch.CalendarError):
        host.add_calendar("alex", key, "Travel", shared_with=["nobody"])
    with pytest.raises(ch.CalendarError):
        host.remove_calendar("robin", key)                 # not theirs
    host.remove_calendar("alex", key)
    assert host.types_for("alex")["types"] == [] and json.loads(ch.extras_file(host.rt.env).read_text()) == {}
