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
    assert cp["others"]["permissions"] == "r"                       # others' calendars: read only
    assert cp["root"]["permissions"] == "R"
    # Every rule that grants anything below the top level is scoped to {user}, so no one can
    # reach another person's calendars or the shared one by its real path.
    for name in ("principal", "others", "calendars"):
        assert cp[name]["collection"].startswith("{user}")


def test_calendar_props():
    props = json.loads(ch.calendar_props("Béré", "#1565c0"))
    assert props["tag"] == "VCALENDAR"
    assert props["D:displayname"] == "Béré"
    assert "VEVENT" in props["C:supported-calendar-component-set"]


class FakeRuntime:
    env = {}

    def __init__(self):
        self.runner = self

    def run(self, cmd, *, input=None, check=True):
        return ""


@pytest.mark.parametrize("bad", ["Greg", "g", "household", "../x", "a b", "x" * 40])
def test_add_person_refuses_unusable_names(bad):
    with pytest.raises(ch.CalendarError):
        ch.CalendarHost(FakeRuntime()).add_person(bad)


def test_password_file_is_under_config(tmp_path):
    assert ch.password_file({"XDG_CONFIG_HOME": str(tmp_path)}, "greg") == tmp_path / "logos" / "calendar-greg-password"


def test_what_each_agent_sees():
    people = ["bere", "greg"]
    greg = ch.calendars_for({"name": "greg", "calendar": {"enabled": True, "person": "greg"}}, people)
    assert greg["full"]["personal"]["path"] == "/greg/personal/"
    assert greg["full"]["household"]["path"] == "/household/calendar/"
    assert greg["busy"] == {}
    # The other person's calendar: seen in full, never changed (it is not in "full")
    agents = {"bere": {"display_name": "Béré's agent", "calendar": {"person": "bere"}}}
    greg = ch.calendars_for({"name": "greg", "calendar": {"enabled": True, "person": "greg"}}, people, agents)
    assert greg["read"] == {"bere": {"path": "/bere/personal/", "label": "Béré"}}
    assert "bere" not in greg["full"]
    house = ch.calendars_for({"name": "household", "calendar": {"enabled": True,
                                                                "free_busy": {"greg": "Greg", "bere": "Béré"}}}, people)
    assert list(house["full"]) == ["household", "other", "birthdays"]   # no one's personal calendar in full
    assert greg["full"]["other"]["path"] == "/household/other/"      # Other: shared, like Household
    assert house["read"] == {}                                       # the household agent: busy times only
    assert house["busy"]["bere"] == {"paths": ["/bere/personal/"], "label": "Béré"}
    with pytest.raises(ch.CalendarError):
        ch.calendars_for({"name": "x", "calendar": {"enabled": True, "person": "nobody"}}, people)


def test_service_config_and_rights():
    cfg = ch.service_config({"greg": {"timezone": "Europe/London", "calendar": {"enabled": True, "person": "greg"}}},
                            {"greg": "tok"}, ["greg"], "pw")
    assert cfg["radicale"] == "http://logos-calendar:5232" and cfg["user"] == "logos-service"
    assert cfg["agents"]["greg"]["token"] == "tok"
    rights = parse(ch.RIGHTS)
    assert rights["service"]["user"] == "logos-service"
    assert "W" not in rights["service"]["permissions"]              # cannot create or delete calendars
    with pytest.raises(ch.CalendarError):
        ch.CalendarHost(FakeRuntime()).add_person("logos-service")


def test_people_get_read_only_reader_keys():
    agents = {"greg": {"display_name": "Greg's agent", "calendar": {"enabled": True, "person": "greg"}, "timezone": "Europe/London"},
              "bere": {"display_name": "Béré's agent", "calendar": {"enabled": True, "person": "bere"}}}
    cfg = ch.service_config(agents, {"greg": "tg", "bere": "tb"}, ["bere", "greg"], "pw", {"greg": "rg", "nobody": "x"})
    reader = cfg["agents"]["person:greg"]
    assert reader["token"] == "rg" and reader["read_only"] is True and reader["busy"] == {}
    assert reader["timezone"] == "Europe/London"
    assert {k: v["path"] for k, v in reader["full"].items()} == {
        "personal": "/greg/personal/", "household": "/household/calendar/", "other": "/household/other/",
        "birthdays": "/household/birthdays/", "bere": "/bere/personal/"}
    assert reader["full"]["bere"]["label"] == "Béré"
    assert "person:nobody" not in cfg["agents"]                      # only people with a calendar account
    assert "read_only" not in cfg["agents"]["greg"]                  # the agents keep what they had


def test_household_and_other_are_the_households_alone():
    # Greg and Béré are the household; Sam was added from the dashboard but is not a member.
    agents = {"greg": {"calendar": {"enabled": True, "person": "greg"}},
              "sam": {"calendar": {"enabled": True, "person": "sam"}},
              "household": {"role": "household", "owners": ["greg", "bere"],
                            "calendar": {"enabled": True, "free_busy": {"greg": "Greg"}}}}
    people = ["bere", "greg", "sam"]
    assert ch.household_people(agents) == ["bere", "greg"]
    assert "other" in ch.calendars_for(agents["greg"], people, agents, ["bere", "greg"])["full"]
    assert "other" in ch.calendars_for(agents["household"], people, agents, ["bere", "greg"])["full"]
    assert list(ch.calendars_for(agents["sam"], people, agents, ["bere", "greg"])["full"]) == ["personal"]
    cfg = ch.service_config(agents, {"greg": "tg", "sam": "ts", "household": "th"}, people, "pw",
                            {"greg": "rg", "bere": "rb", "sam": "rs"})
    seen = {n: "other" in a["full"] for n, a in cfg["agents"].items()}
    assert seen == {n: "household" in a["full"] for n, a in cfg["agents"].items()}
    assert seen == {n: "birthdays" in a["full"] for n, a in cfg["agents"].items()}     # F53: Birthdays the same way
    assert seen == {"greg": True, "household": True, "sam": False,
                    "person:greg": True, "person:bere": True, "person:sam": False}
    # No household agent at all: everyone is the household, as before.
    assert ch.household_people({"greg": agents["greg"]}) is None
    assert "other" in ch.calendars_for(agents["sam"], people, agents, None)["full"]


def test_people_may_change_their_households_calendars_themselves_but_their_agents_may_not():
    # Greg, 30 Nov: Béré (one household with Greg) may write in Greg's calendar from the Calendar screen, with her
    # own editor key. Sam, not in the household, may not, and no one may write in Sam's. The agents keep read only.
    agents = {"greg": {"calendar": {"enabled": True, "person": "greg"}},
              "bere": {"display_name": "Béré's agent", "calendar": {"enabled": True, "person": "bere"}},
              "household": {"role": "household", "owners": ["greg", "bere"], "calendar": {"enabled": True}}}
    people = ["bere", "greg", "sam"]
    cfg = ch.service_config(agents, {"greg": "tg", "bere": "tb", "household": "th"}, people, "pw",
                            {"bere": "rb"}, None, {"bere": "eb", "sam": "es", "nobody": "x"})
    bere = cfg["agents"]["edit:bere"]
    assert bere["token"] == "eb" and "read_only" not in bere
    assert set(bere["full"]) == {"personal", "household", "other", "birthdays", "greg"}
    assert bere["full"]["greg"]["path"] == "/greg/personal/" and set(bere["read"]) == {"sam"}
    sam = cfg["agents"]["edit:sam"]
    assert set(sam["full"]) == {"personal"} and set(sam["read"]) == {"bere", "greg"}
    assert "edit:nobody" not in cfg["agents"]
    assert "greg" in cfg["agents"]["bere"]["read"] and "greg" not in cfg["agents"]["bere"]["full"]   # her agent: never
    assert cfg["agents"]["person:bere"]["read_only"] is True


def test_editor_keys_are_kept_beside_the_reader_keys_and_purged_with_them(tmp_path):
    rt = FakeRuntime()
    rt.env = {"XDG_CONFIG_HOME": str(tmp_path)}
    host = ch.CalendarHost(rt)
    readers, editors = host.reader_tokens(["bere"]), host.reader_tokens(["bere"], ch.EDITOR)
    assert readers["bere"] != editors["bere"]
    assert host.reader_token("bere") == readers["bere"] and host.reader_token("bere", ch.EDITOR) == editors["bere"]
    assert host.reader_tokens(["bere"], ch.EDITOR) == editors                     # made once
    assert oct(ch.readers_file(rt.env).stat().st_mode & 0o777) == "0o600"


def test_birthdays_is_a_shared_pink_calendar_like_other():
    # F53: the household's Birthdays calendar, beside Household and Other
    greg = ch.calendars_for({"name": "greg", "calendar": {"enabled": True, "person": "greg"}}, ["greg"])
    assert greg["full"]["birthdays"]["path"] == "/household/birthdays/"
    assert "add_birthday" in greg["full"]["birthdays"]["label"]          # the agent reads how it is changed
    assert ch.BIRTHDAYS_COLOUR == "#ec4899"


def test_setup_makes_birthdays_and_links_it_only_into_members_accounts(tmp_path):
    # The setup script itself, run here on a folder (no Radicale image): the service already has its fast hash,
    # so no bcrypt is needed.
    import json, subprocess, sys
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "service-password").write_text("pw\n")
    (etc / "users").write_text("logos-service:$2b$04$x\ngreg:$2b$12$g\nbere:$2b$12$b\nsam:$2b$12$s\n")
    req = {"config": "", "rights": "", "gitignore": "", "service": "logos-service",
           "shared_props": ch.calendar_props("Household", "#2e7d32"), "other_props": ch.calendar_props("Other", "#eab308"),
           "birthdays_props": ch.calendar_props("Birthdays", ch.BIRTHDAYS_COLOUR), "add": None, "members": ["bere", "greg"]}

    def run():
        subprocess.run([sys.executable, "-c", ch.SETUP, str(tmp_path)], input=json.dumps(req),
                       capture_output=True, text=True, check=True)
    run()
    top = tmp_path / "collections" / "collection-root"
    props = json.loads((top / "household" / "birthdays" / ".Radicale.props").read_text())
    assert props["D:displayname"] == "Birthdays" and props["ICAL:calendar-color"] == "#ec4899"
    assert (top / "greg" / "birthdays").is_symlink() and (top / "bere" / "birthdays").is_symlink()
    assert not (top / "sam" / "birthdays").exists()                    # not a member: not linked in
    assert str((top / "greg" / "birthdays").readlink()) == "../household/birthdays"
    req["members"] = ["greg"]                                           # Béré leaves the household: taken away
    run()
    assert not (top / "bere" / "birthdays").exists() and (top / "greg" / "birthdays").is_symlink()
