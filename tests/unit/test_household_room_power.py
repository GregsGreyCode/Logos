"""Household admins can remove people from their household's group (gateway/household_room_power.py)."""
import copy

import pytest
import yaml

from gateway import household_room_power as hrp
from gateway import households as hh
from tests.unit.test_people import GREG, HOUSEHOLD, Runtime

AGENT, ALEX, SAM, KIM = "@household-agent:home.test", "@alex:home.test", "@sam:home.test", "@kim:home.test"

#: What the private_chat preset gives the room the household agent made.
PRESET = {"users": {AGENT: 100}, "users_default": 0, "events_default": 0, "state_default": 50, "ban": 50,
          "kick": 50, "redact": 50, "invite": 0, "notifications": {"room": 50},
          "events": {"m.room.name": 50, "m.room.avatar": 50, "m.room.power_levels": 100,
                     "m.room.history_visibility": 100, "m.room.encryption": 100, "m.reaction": 0}}


def test_an_admin_gets_50_and_the_room_keeps_everything_else_for_the_agent():
    new, added, removed, rules = hrp.plan(PRESET, AGENT, [ALEX])
    assert added == [ALEX] and removed == []
    assert new["users"] == {AGENT: 100, ALEX: 50}                     # the agent stays at 100, above them
    assert new["kick"] == 50 and new["invite"] == 0                   # enough to remove and invite
    assert new["ban"] == new["redact"] == new["state_default"] == 100  # but not to ban, redact or change the room
    assert new["events"]["m.room.name"] == new["events"]["m.room.avatar"] == 100
    assert new["events"]["m.reaction"] == 0 and new["events"]["m.room.power_levels"] == 100
    assert new["notifications"] == {"room": 50} and new["users_default"] == 0
    assert PRESET["users"] == {AGENT: 100}                            # the content read is not changed in place


def test_running_it_again_changes_nothing():
    once, *_ = hrp.plan(PRESET, AGENT, [ALEX])
    again, added, removed, rules = hrp.plan(once, AGENT, [ALEX])
    assert again == once and (added, removed, rules) == ([], [], {})


def test_someone_no_longer_admin_goes_back_to_the_default_and_other_levels_are_left_alone():
    room = {**copy.deepcopy(PRESET), "users": {AGENT: 100, ALEX: 50, SAM: 50, KIM: 75}}
    new, added, removed, _ = hrp.plan(room, AGENT, [SAM])
    assert removed == [ALEX] and added == []
    assert new["users"] == {AGENT: 100, SAM: 50, KIM: 75}


def test_the_agent_is_never_lowered_nor_raised_and_nothing_is_done_when_it_could_not():
    new, added, _, _ = hrp.plan(PRESET, AGENT, [AGENT, ALEX])
    assert new["users"][AGENT] == 100 and added == [ALEX]
    weak = {**PRESET, "users": {AGENT: 50}}
    assert hrp.plan(weak, AGENT, [ALEX]) == (weak, [], [], {})
    high = {**PRESET, "kick": 80, "invite": 60}                       # rules above an admin come down to 50
    new, *_ = hrp.plan(high, AGENT, [ALEX])
    assert new["kick"] == 50 and new["invite"] == 50


def test_a_room_whose_creators_are_not_listed():
    room = {k: v for k, v in PRESET.items() if k != "users"}
    new, added, _, _ = hrp.plan(room, AGENT, [ALEX], agent_is_creator=True)
    assert new["users"] == {ALEX: 50} and AGENT not in new["users"]


# ── keeping it in sync ───────────────────────────────────────────────────────────────────────────

class Server:
    """The household's chat server: power levels per room, read and written with the agent's token."""
    server = "home.test"

    def __init__(self, levels=None, version="10"):
        self.levels = {"!group:home.test": copy.deepcopy(levels or PRESET)}
        self.version, self.writes, self.taken = version, [], {"alex", "sam", "kim"}

    def settings(self):
        return {"MATRIX_SERVER_NAME": self.server}

    def user_id(self, local):
        return f"@{local}:{self.server}"

    def available(self, local):
        return local not in self.taken

    maker = AGENT

    def create_event(self, token, room):
        return {"sender": self.maker, "content": {"room_version": self.version}}

    def room_state(self, token, room, kind, key=""):
        assert token == "tok" and kind == "m.room.power_levels"
        return copy.deepcopy(self.levels[room])

    def set_room_state(self, token, room, kind, content, key=""):
        assert token == "tok" and kind == "m.room.power_levels"
        self.writes.append(copy.deepcopy(content))
        self.levels[room] = copy.deepcopy(content)
        return {"event_id": "$x"}


@pytest.fixture
def home(tmp_path):
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    household = {**HOUSEHOLD, "owners": ["alex", "sam", "kim"],
                 "matrix": {"enabled": True, "allowed_users": [], "home_room": "!group:home.test"}}
    (repo / "agents" / "household.yaml").write_text(yaml.safe_dump(household))
    (repo / "agents" / "greg.yaml").write_text(yaml.safe_dump(GREG))
    env = {"HOME": str(tmp_path / "home"), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    rt = Runtime(repo, env)
    log = []
    everyone = ["alex", "sam", "kim"]

    def run(server, managers=(), active=everyone):
        return hrp.reconcile(rt, env, matrix=server, who=(managers, active), login=lambda n: (AGENT, "tok"),
                             audit=lambda by, action, household, **m: log.append((action, household, m)))

    def set_admin(username, on):
        agents = {n: rt.load(n) for n in rt.defined()}
        data = hh.materialise(env, agents)
        hh.set_admin(data, hh.FIRST, username, on, hh.homes_of(data, agents))
        hh.write(env, data)
    return {"run": run, "set_admin": set_admin, "log": log, "rt": rt, "env": env}


def test_whoever_manages_logos_in_the_household_gets_the_level_and_it_is_logged_by_name(home):
    s = Server()
    [r] = home["run"](s, managers=["alex", "nobody"])
    assert r["household"] == "household" and r["state"] == "changed" and r["set"] == ["alex"]
    assert s.levels["!group:home.test"]["users"] == {AGENT: 100, ALEX: 50}
    assert ("household_room_admin_level_set", "household", {"username": "alex", "level": 50}) in home["log"]
    assert all("@" not in str(entry) and "!" not in str(entry) for entry in home["log"])   # names only
    assert "!" not in str(r) and AGENT not in str(r)                  # the report too
    assert r["agent_level"] == 100 and r["levels"] == {"alex": 50} and r["kick"] == 50


def test_reconcile_is_idempotent(home):
    s = Server()
    home["run"](s, managers=["alex"])
    home["log"].clear()
    [r] = home["run"](s, managers=["alex"])
    assert r["state"] == "ok" and len(s.writes) == 1 and home["log"] == []


def test_making_and_unmaking_a_household_admin_follows_and_non_admins_stay_at_0(home):
    s = Server()
    home["set_admin"]("sam", True)
    home["run"](s)
    assert s.levels["!group:home.test"]["users"] == {AGENT: 100, SAM: 50}       # kim, not an admin, stays at 0
    home["set_admin"]("sam", False)
    [r] = home["run"](s)
    assert r["unset"] == ["sam"] and s.levels["!group:home.test"]["users"] == {AGENT: 100}
    assert s.levels["!group:home.test"]["ban"] == 100                           # the rules stay as made
    assert ("household_room_admin_level_unset", "household", {"username": "sam"}) in home["log"]


def test_someone_who_cannot_sign_in_gets_no_level(home):
    s = Server()
    home["set_admin"]("sam", True)
    home["run"](s, active=["alex", "kim"])
    assert SAM not in s.levels["!group:home.test"]["users"]


def test_a_version_12_room_made_by_the_agent_works_and_one_made_by_a_person_is_left_alone(home):
    unlisted = {k: v for k, v in PRESET.items() if k != "users"}
    s = Server(levels=unlisted, version="12")
    [r] = home["run"](s, managers=["alex"])
    assert r["state"] == "changed" and s.levels["!group:home.test"]["users"] == {ALEX: 50}
    assert r["agent_level"] == "creator"
    s = Server(levels=unlisted, version="12")
    s.maker = "@alex:home.test"                    # a person made it: the agent has the default level, 0
    [r] = home["run"](s, managers=["alex", "sam"])
    assert r["state"] == "agent has no power here" and s.writes == [] and r["agent_level"] == 0


def test_without_a_group_chat_or_a_login_nothing_is_written(home):
    s = Server()
    [r] = hrp.reconcile(home["rt"], home["env"], matrix=s, who=(["alex"], ["alex"]), login=lambda n: ("", ""))
    assert r["state"] == "failed" and s.writes == []


# ── the hooks ────────────────────────────────────────────────────────────────────────────────────

from tests.unit.test_households import api  # noqa: E402,F401  (the Settings › Households fixture)


def test_a_change_of_household_admin_or_household_brings_the_levels_up_to_date(api, monkeypatch):
    calls = []
    monkeypatch.setattr(hrp, "schedule", lambda app, only=None, by=None: calls.append(only))
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "household"})
    assert calls == [None]                                       # a move: every household
    assert api["call"]("PUT", "/api/v2/households/household/admins/bere", {"on": True})[0] == 200
    assert api["call"]("PUT", "/api/v2/households/household/admins/bere", {"on": False})[0] == 200
    assert calls == [None, "household", "household"]


def test_a_new_household_group_gets_its_admins_levels_as_it_is_made(api, monkeypatch):
    import gateway.auth.db as auth_db
    from gateway import household_agents as ha
    from tests.unit.test_households import FakeCalendar, FakeMatrix, add_kim
    monkeypatch.setattr(hrp, "schedule", lambda app, only=None, by=None: None)
    add_kim(api)
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "rivers"})
    assert api["call"]("PUT", "/api/v2/households/rivers/admins/kim", {"on": True})[0] == 200

    class Mx(FakeMatrix):
        levels = None

        def create_event(self, token, room):
            return {"sender": self.user_id("household-rivers-agent"), "content": {"room_version": "10"}}

        def room_state(self, token, room, kind, key=""):
            assert token == "tok-household-rivers" and room == "!rivers:home.test"
            return copy.deepcopy(self.levels or {**PRESET, "users": {self.user_id("household-rivers-agent"): 100}})

        def set_room_state(self, token, room, kind, content, key=""):
            self.levels = copy.deepcopy(content)
            return {}
    mx = Mx()
    mx.taken |= {"kim"}
    steps = ha.set_up(api["rt"], api["env"], "rivers", auth_db, matrix=mx, calendar=FakeCalendar())
    assert [s["state"] for s in steps] == ["ok"] * 4, steps
    assert mx.levels["users"] == {"@household-rivers-agent:home.test": 100, KIM: 50} and mx.levels["kick"] == 50
