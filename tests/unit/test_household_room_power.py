"""Household admins can remove people from their household's group (gateway/household_room_power.py)."""
import copy

import pytest
import yaml

from gateway import household_room_power as hrp
from gateway import households as hh
from tests.unit.test_people import GARY, HOUSEHOLD, Runtime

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
    (repo / "agents" / "gary.yaml").write_text(yaml.safe_dump(GARY))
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
    assert api["call"]("PUT", "/api/v2/households/household/admins/bela", {"on": True})[0] == 200
    assert api["call"]("PUT", "/api/v2/households/household/admins/bela", {"on": False})[0] == 200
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


# ── from a member's own chat: GET/POST /api/v2/households/{id}/room-levels (chat-mx.js) ─────────────────────────

@pytest.fixture
def levels(api, monkeypatch):
    """The Settings › Households fixture (gary manages Logos, bela a member, kim in no household) with the household's
    group, and its chat server."""
    from gateway import matrix_host as mh
    from tests.unit.test_households import FakeMatrix
    rt = api["rt"]
    path = rt.repo / "agents" / "household.yaml"
    d = yaml.safe_load(path.read_text())
    d["matrix"] = {"enabled": True, "allowed_users": [], "home_room": "!group:home.test"}
    path.write_text(yaml.safe_dump(d))
    mx = FakeMatrix()
    mx.taken |= {"bela", "kim"}
    monkeypatch.setattr(mh, "MatrixHost", lambda runtime: mx)
    return {**api, "mx": mx}


def test_a_member_is_told_what_logos_wants_in_their_households_group(levels):
    status, got = levels["call"]("GET", "/api/v2/households/household/room-levels", who=levels["member"])
    assert status == 200, got
    assert got["room_id"] == "!group:home.test" and got["household"] == "household"
    assert got["agent_id"] == "@household-agent:home.test"
    assert got["want"]["users"] == {"@gary:home.test": 50}             # whoever manages Logos, in the household
    assert got["want"]["rules"] == hrp.RULES and hrp.RULES["at_most"] == {"kick": 50, "invite": 50}
    assert hrp.RULES["kept_above"] == ["ban", "redact", "state_default"]
    # A household admin made: they are wanted too.
    assert levels["call"]("PUT", "/api/v2/households/household/admins/bela", {"on": True})[0] == 200
    _, got = levels["call"]("GET", "/api/v2/households/household/room-levels")
    assert got["want"]["users"] == {"@gary:home.test": 50, "@bela:home.test": 50}


def test_the_wanted_levels_are_those_the_household_agent_would_set(levels):
    """The same people as reconcile gives 50, and the rules it keeps (plan, on the room as the agent made it)."""
    assert levels["call"]("PUT", "/api/v2/households/household/admins/bela", {"on": True})[0] == 200
    _, got = levels["call"]("GET", "/api/v2/households/household/room-levels", who=levels["member"])
    agent = got["agent_id"]
    s = Server(levels={**PRESET, "users": {agent: 100}})
    s.taken = {"gary", "bela", "kim"}
    hrp.reconcile(levels["rt"], levels["env"], matrix=s, who=hrp.accounts(), login=lambda n: (agent, "tok"))
    after = s.levels["!group:home.test"]
    assert {u: lvl for u, lvl in after["users"].items() if u != agent} == got["want"]["users"]
    assert all(after[k] <= lvl for k, lvl in got["want"]["rules"]["at_most"].items())
    assert all(after[k] > hrp.ADMIN_LEVEL for k in got["want"]["rules"]["kept_above"])


def test_someone_of_no_household_or_another_is_refused(levels):
    import gateway.auth.db as auth_db
    kim = auth_db.get_user_by_username("kim")
    status, got = levels["call"]("GET", "/api/v2/households/household/room-levels", who=kim)
    assert status == 403 and "want" not in got
    # Kim in a household of their own: still refused this one's, and theirs has no group chat yet.
    levels["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    levels["call"]("PUT", "/api/v2/households/people/kim", {"household": "rivers"})
    assert levels["call"]("GET", "/api/v2/households/household/room-levels", who=kim)[0] == 403
    assert levels["call"]("GET", "/api/v2/households/rivers/room-levels", who=kim)[0] == 404
    assert levels["call"]("POST", "/api/v2/households/household/room-levels/applied", {"set": []}, who=kim)[0] == 403
    # Whoever manages Logos, moved out of the household, is refused it too: members only.
    levels["call"]("PUT", "/api/v2/households/people/gary", {"household": "rivers"})
    assert levels["call"]("GET", "/api/v2/households/household/room-levels")[0] == 403


def test_what_the_chat_did_is_logged_by_name_only(levels):
    import gateway.auth.db as auth_db
    status, got = levels["call"]("POST", "/api/v2/households/household/room-levels/applied",
                                 {"set": ["@gary:home.test", "@stranger:elsewhere.test"], "unset": ["@old:home.test", "not an id"],
                                  "rules": {"kick": 50, "ban": 100, "events.m.room.name": 100, "bad key!": 1, "x": "y"}},
                                 who=levels["member"])
    assert status == 200 and got["logged"] == 3
    rows = auth_db.list_audit(["household_room_admin_level_set", "household_room_admin_level_unset", "household_room_rules_set"])
    metas = [{k: v for k, v in r["metadata"].items() if k != "household"} for r in rows]
    assert {"username": "gary", "level": 50, "via": "chat"} in metas and {"username": "old", "via": "chat"} in metas
    assert {"rules": {"kick": 50, "ban": 100, "events.m.room.name": 100}, "via": "chat"} in metas
    assert "@" not in str(metas) and "!" not in str(metas) and "stranger" not in str(metas)
    assert all(r["by_username"] == "bela" and r["target_id"] == "household" for r in rows)


def test_asking_changes_nothing_on_the_chat_server(levels):
    levels["mx"].set_room_state = lambda *a, **k: pytest.fail("the gateway wrote to the room")
    assert levels["call"]("GET", "/api/v2/households/household/room-levels", who=levels["member"])[0] == 200


def test_the_agents_list_says_which_household_its_household_agent_is(tmp_path):
    assert hh.agent_home({"role": "household"}) == "household"
    assert hh.agent_home({"role": "household", "household_id": "rivers"}) == "rivers"
    assert hh.agent_home({"owners": ["kim"]}) is None


def test_a_household_admin_may_change_whether_agents_follow_the_group():
    new, _, _, rules = hrp.plan(PRESET, AGENT, [ALEX])
    assert new["events"][hrp.FOLLOW_TYPE] == 50 and rules[f"events.{hrp.FOLLOW_TYPE}"] == 50
    assert new["state_default"] == 100 and new["events"]["m.room.name"] == 100        # the rest of the room stays the agent's
    again, _, _, rules2 = hrp.plan(new, AGENT, [ALEX])
    assert again == new and rules2 == {}                                              # never raised back to the agent's level
    mine = {**copy.deepcopy(PRESET), "events": {**PRESET["events"], hrp.FOLLOW_TYPE: 100}}
    assert hrp.plan(mine, AGENT, [ALEX])[0]["events"][hrp.FOLLOW_TYPE] == 50           # asks no more than an admin has
    assert hrp.RULES["events_at"] == {hrp.FOLLOW_TYPE: 50}                            # told to a person's own chat the same way
