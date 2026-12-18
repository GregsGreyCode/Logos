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
        self.renames, self.invites, self.kicks, self.unreadable, self.refuse = [], [], [], False, False
        join = {"membership": "join", "sender": "", "was": ""}
        self.members = {u: dict(join) for u in (AGENT, ALEX, SAM, KIM)}

    def settings(self):
        return {"MATRIX_SERVER_NAME": self.server}

    def user_id(self, local):
        return f"@{local}:{self.server}"

    def available(self, local):
        return local not in self.taken

    maker = AGENT

    def create_event(self, token, room):
        return {"sender": self.maker, "content": {"room_version": self.version}}

    name = "Household"                             # the room's own name; the household's is "Household" too

    def room_state(self, token, room, kind, key=""):
        assert token == "tok" and kind in ("m.room.power_levels", "m.room.name")
        return {"name": self.name} if kind == "m.room.name" else copy.deepcopy(self.levels[room])

    def set_room_state(self, token, room, kind, content, key=""):
        assert token == "tok" and kind in ("m.room.power_levels", "m.room.name")
        if kind == "m.room.name":
            self.name = content["name"]
            self.renames.append(content["name"])
            return {"event_id": "$n"}
        self.writes.append(copy.deepcopy(content))
        self.levels[room] = copy.deepcopy(content)
        return {"event_id": "$x"}

    # who is in the room: {Matrix ID: {"membership", "sender", "was"}}; the agent and the three people by default
    def room_members(self, token, room):
        assert token == "tok"
        if self.unreadable:
            raise RuntimeError("no answer")
        return copy.deepcopy(self.members)

    def invite(self, token, room, user_id):
        self.invites.append(user_id)
        self.members[user_id] = {"membership": "invite", "sender": AGENT, "was": ""}
        return {"errcode": "M_FORBIDDEN"} if self.refuse else {}

    def kick(self, token, room, user_id, reason=""):
        self.kicks.append((user_id, reason))
        self.members[user_id] = {"membership": "leave", "sender": AGENT, "was": "join"}
        return {"errcode": "M_FORBIDDEN"} if self.refuse else {}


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
            if kind == "m.room.name":
                return {"name": "The Rivers"}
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


# ── the household's chat: its name and its members ─────────────────────────────────────────────────────────────

OTHER = "@other:home.test"
J = {"membership": "join", "sender": "", "was": ""}


def _m(**who):
    return {k: dict(v) for k, v in who.items()}


def test_members_plan_invites_the_missing_and_takes_out_the_rest_but_never_the_agent():
    cur = {AGENT: J, ALEX: J, OTHER: J, "@bot-agent:home.test": J}
    assert hrp.members_plan(cur, [ALEX, SAM], AGENT) == ([SAM], ["@bot-agent:home.test", OTHER])
    assert hrp.members_plan({AGENT: J, ALEX: J, SAM: J}, [ALEX, SAM, AGENT], AGENT) == ([], [])      # all right


def test_a_pending_invitation_is_not_sent_again_and_a_declined_one_is_not_either():
    pending = {"membership": "invite", "sender": AGENT, "was": ""}
    declined = {"membership": "leave", "sender": SAM, "was": "invite"}
    assert hrp.members_plan({AGENT: J, ALEX: J, SAM: pending}, [ALEX, SAM], AGENT) == ([], [])
    assert hrp.members_plan({AGENT: J, ALEX: J, SAM: declined}, [ALEX, SAM], AGENT) == ([], [])
    unknown = {"membership": "leave", "sender": SAM, "was": ""}          # the server did not say what it was before
    assert hrp.members_plan({AGENT: J, ALEX: J, SAM: unknown}, [ALEX, SAM], AGENT) == ([], [])


def test_someone_who_left_by_hand_after_joining_or_was_taken_out_is_invited_again_but_never_a_banned_one():
    left = {"membership": "leave", "sender": SAM, "was": "join"}
    taken = {"membership": "leave", "sender": ALEX, "was": "join"}
    banned = {"membership": "ban", "sender": ALEX, "was": "join"}
    assert hrp.members_plan({AGENT: J, ALEX: J, SAM: left}, [ALEX, SAM], AGENT)[0] == [SAM]
    assert hrp.members_plan({AGENT: J, ALEX: J, SAM: taken}, [ALEX, SAM], AGENT)[0] == [SAM]
    assert hrp.members_plan({AGENT: J, ALEX: J, SAM: banned}, [ALEX, SAM], AGENT) == ([], [])


def test_nothing_is_done_when_nobody_is_wanted_or_someone_has_no_chat_id_or_it_would_empty_the_room():
    cur = {AGENT: J, ALEX: J, OTHER: J}
    assert hrp.members_plan(cur, [], AGENT) == ([], [])                                  # the people were not read
    assert hrp.members_plan(cur, [AGENT], AGENT) == ([], [])                             # only the agent: the same
    assert hrp.members_plan(cur, [ALEX], AGENT, complete=False) == ([], [])             # someone is missing from the list
    # Nobody wanted is in the room and nobody could be invited: taking the strays out would leave no one.
    banned = {"membership": "ban", "sender": ALEX, "was": "join"}
    assert hrp.members_plan({AGENT: J, OTHER: J, SAM: banned}, [SAM], AGENT) == ([], [])
    # Invited at the same time, the strays go.
    assert hrp.members_plan({AGENT: J, OTHER: J}, [SAM], AGENT) == ([SAM], [OTHER])


def test_ids_are_compared_in_lowercase():
    assert hrp.members_plan({AGENT: J, "@Alex:home.test": J}, [ALEX], AGENT) == ([], [])


def test_reconcile_names_the_room_and_takes_out_strangers_and_logs_each_by_name(home):
    s = Server()
    s.name = "Household Group"
    s.members[OTHER] = dict(J)
    [r] = home["run"](s)
    assert s.renames == ["Household"] and s.kicks == [(OTHER, hrp.KICK_REASON)] and s.invites == []
    assert r["state"] == "changed" and r["members"]["removed"] == ["other"] and r["members"]["renamed"] is True
    acts = [(a, m.get("username")) for a, _h, m in home["log"] if a.startswith("household_room_m") or a == "household_room_renamed"]
    assert ("household_room_member_removed", "other") in acts and ("household_room_renamed", None) in acts
    assert all("@" not in str(e) and "!" not in str(e) for e in home["log"])
    home["log"].clear()
    [r] = home["run"](s)                                            # again: all right, nothing sent
    assert len(s.kicks) == 1 and len(s.renames) == 1 and r["state"] == "ok" and home["log"] == []


def test_reconcile_invites_a_person_added_to_the_household_once(home):
    s = Server()
    del s.members[KIM]
    home["run"](s)
    assert s.invites == [KIM]
    home["run"](s)                                                   # pending: not sent again
    assert s.invites == [KIM]
    s.members[KIM] = {"membership": "leave", "sender": KIM, "was": "invite"}      # they declined
    home["run"](s)
    assert s.invites == [KIM]


def test_someone_who_cannot_sign_in_is_not_invited_and_is_taken_out(home):
    s = Server()
    home["run"](s, active=["alex", "sam"])
    assert s.kicks == [(KIM, hrp.KICK_REASON)] and s.invites == []


def test_nothing_is_taken_out_when_the_household_people_cannot_be_read_or_have_no_chat_id(home):
    s = Server()
    home["run"](s, active=[])                                        # nobody can sign in: an empty answer
    assert s.kicks == [] and s.invites == [] and s.renames == []
    s = Server()
    s.taken = {"alex", "sam"}                                        # kim has no chat account: not in the list
    home["run"](s)
    assert s.kicks == []                                             # so nobody is taken out (kim would be)


def test_a_failed_read_of_the_room_changes_nothing_and_a_refusal_is_reported(home):
    s = Server()
    s.unreadable = True
    s.members[OTHER] = dict(J)
    [r] = home["run"](s)
    assert s.kicks == [] and r["members"]["failed"] and r["members"]["removed"] == []
    s.unreadable, s.refuse = False, True
    [r] = home["run"](s)
    assert r["members"]["removed"] == [] and "could not take out other" in r["members"]["failed"][0]


def test_a_room_the_agent_has_no_power_in_is_left_to_its_maker(home):
    unlisted = {k: v for k, v in PRESET.items() if k != "users"}
    s = Server(levels=unlisted, version="12")
    s.maker = ALEX
    s.name = "Household Group"
    s.members[OTHER] = dict(J)
    del s.members[KIM]
    [r] = home["run"](s)
    assert r["state"] == "agent has no power here" and s.kicks == [] and s.invites == [] and s.renames == []


def test_desired_says_the_name_and_the_members_and_whether_every_one_has_a_chat_id(levels):
    _, got = levels["call"]("GET", "/api/v2/households/household/room-levels", who=levels["member"])
    assert got["want"]["name"] == "Household" and got["want"]["complete"] is True
    assert "@gary:home.test" in got["want"]["members"] and "@household-agent:home.test" not in got["want"]["members"]
    assert "@kim:home.test" not in got["want"]["members"]            # in no household
    levels["mx"].taken -= {"bela"}                                   # bela's chat account is not there
    _, got = levels["call"]("GET", "/api/v2/households/household/room-levels", who=levels["member"])
    assert got["want"]["complete"] is False


def test_what_a_members_chat_did_to_the_members_and_name_is_logged_by_name_and_only_what_logos_wanted(levels):
    import gateway.auth.db as auth_db
    _, got = levels["call"]("GET", "/api/v2/households/household/room-levels", who=levels["member"])
    mine = got["want"]["members"][0]
    status, out = levels["call"]("POST", "/api/v2/households/household/room-levels/applied",
                                 {"invited": [mine, "@stranger:home.test"], "removed": ["@old:home.test", mine, got["agent_id"]],
                                  "renamed": True}, who=levels["member"])
    assert status == 200 and out["logged"] == 3
    rows = auth_db.list_audit(["household_room_member_invited", "household_room_member_removed", "household_room_renamed"])
    kinds = sorted(r["action"] for r in rows)
    assert kinds == ["household_room_member_invited", "household_room_member_removed", "household_room_renamed"]
    assert "@" not in str([r["metadata"] for r in rows]) and "stranger" not in str([r["metadata"] for r in rows])


# ── making the household's chat when there is none ─────────────────────────────────────────────────────────────

class Maker(Server):
    """A chat server that also makes the household's chat, as MatrixHost.household_room does."""

    def __init__(self):
        super().__init__()
        self.made, self.marked = [], {}

    def household_room(self, token, name, invitees, household=""):
        assert token == "tok"
        self.made.append((name, sorted(invitees)))
        self.marked[household] = f"!made{len(self.made)}:home.test"
        return self.marked[household]

    def find_household_room(self, token, household):
        return self.marked.get(household, "")

    def secure_history(self, token, room, adopt=False):
        return False


@pytest.fixture
def bare(tmp_path):
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    household = {**HOUSEHOLD, "owners": ["alex", "sam", "kim"], "matrix": {"enabled": True, "allowed_users": []}}
    (repo / "agents" / "household.yaml").write_text(yaml.safe_dump(household))
    (repo / "agents" / "gary.yaml").write_text(yaml.safe_dump(GARY))
    env = {"HOME": str(tmp_path / "home"), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    rt = Runtime(repo, env)
    log = []

    def run(server, active=("alex", "sam", "kim"), login=lambda n: (AGENT, "tok")):
        return hrp.reconcile(rt, env, matrix=server, who=([], list(active)), login=login,
                             audit=lambda by, action, household, **m: log.append((action, household, m)))
    return {"run": run, "rt": rt, "env": env, "log": log, "repo": repo}


def test_a_new_install_gets_the_household_chat_made_named_after_the_household_and_written_to_its_definition(bare):
    s = Maker()
    [r] = bare["run"](s)
    assert s.made == [("Household", sorted([ALEX, SAM, KIM]))] and r.get("made") is True
    assert bare["rt"].load("household")["matrix"]["home_room"] == "!made1:home.test"
    assert (bare["repo"] / "agents" / "household.local.yaml").exists()           # the repo's own file is not touched
    assert "home_room" not in (bare["repo"] / "agents" / "household.yaml").read_text()
    assert ("household_room_made", "household", {}) in bare["log"]
    [r] = bare["run"](s)                                                         # again: nothing new
    assert len(s.made) == 1


def test_a_hand_made_chat_set_as_home_room_means_nothing_new_is_made(home):
    s = Maker()
    home["run"](s)
    assert s.made == []


def test_no_chat_is_made_without_a_login_or_without_people_or_with_chat_off(bare):
    s = Maker()
    bare["run"](s, login=lambda n: ("", ""))
    bare["run"](s, active=[])
    bare["run"](s, login=lambda n: (_ for _ in ()).throw(RuntimeError("no volume")))
    assert s.made == []
    d = yaml.safe_load((bare["repo"] / "agents" / "household.yaml").read_text())
    d["matrix"]["enabled"] = False
    (bare["repo"] / "agents" / "household.yaml").write_text(yaml.safe_dump(d))
    bare["run"](s)
    assert s.made == []


def test_if_the_definition_cannot_be_written_the_room_is_found_again_not_made_twice(bare, monkeypatch):
    s = Maker()
    real = hrp.save_home_room
    monkeypatch.setattr(hrp, "save_home_room", lambda *a, **k: (_ for _ in ()).throw(OSError("read only")))
    [r] = bare["run"](s)
    assert r["state"] == "failed" and len(s.made) == 1 and bare["log"] == []
    monkeypatch.setattr(hrp, "save_home_room", real)
    bare["run"](s)
    assert len(s.made) == 1 and bare["rt"].load("household")["matrix"]["home_room"] == "!made1:home.test"


def test_a_private_agents_definition_gets_its_home_room_in_its_own_file(tmp_path):
    from gateway import household_agents as ha
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    env = {"HOME": str(tmp_path / "home"), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    rt = Runtime(repo, env)
    agent = {**HOUSEHOLD, "name": "household-rivers", "role": "household", "household_id": "rivers", "owners": ["kim"],
             "matrix": {"enabled": True, "allowed_users": []}}
    ha.write_definition(rt, agent, "The Rivers")
    hrp.save_home_room(rt, "household-rivers", "!r:home.test", "The Rivers")
    got = yaml.safe_load(rt.definition_path("household-rivers").read_text())
    assert got["matrix"]["home_room"] == "!r:home.test" and got["owners"] == ["kim"]


# ── a person added later reads the household's chat from their invitation on ─────────────────────────────────────

import threading
import urllib.parse

MARK, HIST = "org.logos.household_chat", "m.room.history_visibility"


class Calls:
    """A chat server's answers to the calls of MatrixHost, with state events kept per room. ``keeps``: the server
    keeps what was asked for the history setting (else it stays the preset's "shared", also after a PUT). ``hook``: a
    function of (method, path, body) that may answer a call itself (or raise) before the server does."""

    def __init__(self, keeps=True, put_error=False):
        self.state, self.log, self.keeps, self.put_error, self.hook = {}, [], keeps, put_error, None

    def __call__(self, path, body=None, token="", method=""):
        method = method or ("POST" if body is not None else "GET")
        self.log.append((method, path, body))
        if self.hook:
            answer = self.hook(method, path, body)
            if answer is not None:
                return answer
        if path.endswith("/createRoom"):
            room = f"!new{len(self.state) + 1}:home.test"
            self.state[room] = {HIST: {"history_visibility": "shared"}}                              # the preset's
            for e in body["initial_state"]:
                if e["type"] != HIST or self.keeps:
                    self.state[room][e["type"]] = dict(e["content"])
            return {"room_id": room}
        if path.endswith("/joined_rooms"):
            return {"joined_rooms": list(self.state)}
        parts = path.split("/rooms/")[1].split("/state/")
        room, kind = urllib.parse.unquote(parts[0]), urllib.parse.unquote(parts[1].split("/")[0])
        if method == "PUT":
            if self.put_error is True or self.put_error == kind:
                return {"errcode": "M_FORBIDDEN"}
            if kind != HIST or self.keeps:
                self.state[room][kind] = dict(body)
            return {"event_id": "$x"}
        return dict(self.state.get(room, {}).get(kind) or {"errcode": "M_NOT_FOUND"})

    def calls(self, method, kind=None):
        return [(p, b) for m, p, b in self.log if m == method and (kind is None or urllib.parse.quote(kind, safe="") in p)]


def _host(calls):
    from gateway.matrix_host import MatrixHost
    host = MatrixHost.__new__(MatrixHost)
    host._call = calls
    return host


def test_the_chat_is_made_with_history_from_the_invitation_and_nobody_invited_and_confirmed_in_its_marker():
    calls = Calls()
    room = _host(calls).household_room("tok", "Home", [SAM, ALEX], "household")
    create = next(b for _m, p, b in calls.log if p.endswith("/createRoom"))
    states = {e["type"]: e["content"] for e in create["initial_state"]}
    assert create["invite"] == [] and "m.room.encryption" in states
    assert states[HIST] == {"history_visibility": "invited"}
    assert states[MARK] == {"household": "household", "history": "invited"}
    assert calls.state[room][MARK]["history_ok"] is True and calls.state[room][HIST] == {"history_visibility": "invited"}
    assert not any(p.endswith("/invite") for _m, p, _b in calls.log)


def test_a_server_that_keeps_shared_is_put_right_by_one_write_and_read_again_after_it():
    from gateway.matrix_host import MatrixError
    calls = Calls(keeps=False)
    host = _host(calls)
    with pytest.raises(MatrixError):
        host.household_room("tok", "Home", [], "household")
    room = "!new1:home.test"
    calls.keeps = True
    calls.log.clear()
    assert host.secure_history("tok", room) is True
    kinds = [(m, urllib.parse.unquote(p.split("/state/")[1]).rstrip("/")) for m, p, _b in calls.log]
    assert kinds == [("GET", MARK), ("GET", HIST), ("PUT", HIST), ("GET", HIST), ("PUT", MARK)]
    assert calls.state[room][HIST] == {"history_visibility": "invited"} and calls.state[room][MARK]["history_ok"] is True


def test_a_server_that_does_not_hold_the_setting_leaves_the_chat_unusable_and_unmarked_until_it_does():
    from gateway.matrix_host import MatrixError
    calls = Calls(keeps=False)
    host = _host(calls)
    with pytest.raises(MatrixError, match="did not keep"):
        host.household_room("tok", "Home", [], "household")
    room = "!new1:home.test"
    assert "history_ok" not in calls.state[room][MARK]
    calls.put_error = True
    with pytest.raises(MatrixError, match="could not set"):
        host.secure_history("tok", room)
    calls.put_error, calls.keeps = False, True
    assert host.secure_history("tok", room) is True and host.secure_history("tok", room) is False


def test_a_refused_note_in_the_marker_is_not_a_confirmation():
    from gateway.matrix_host import MatrixError
    calls = Calls(put_error=MARK)
    with pytest.raises(MatrixError, match="note"):
        _host(calls).household_room("tok", "Home", [], "household")
    assert "history_ok" not in calls.state["!new1:home.test"][MARK]


def test_a_marker_that_cannot_be_read_is_not_a_reason_to_go_on():
    from gateway.matrix_host import MatrixError
    calls = Calls()
    host = _host(calls)
    calls.hook = lambda m, p, b: {"errcode": "M_LIMIT_EXCEEDED"} if m == "GET" and MARK in p else None
    with pytest.raises(MatrixError, match="marker"):                          # just made: nobody gets into it
        host.household_room("tok", "Home", [], "household")
    room = "!new1:home.test"
    calls.state[room][HIST] = {"history_visibility": "shared"}
    with pytest.raises(MatrixError, match="marker"):                          # found again: the same
        host.secure_history("tok", room, adopt=True)
    calls.hook = lambda m, p, b: {"errcode": "M_NOT_FOUND"} if m == "GET" and MARK in p else None
    assert host.secure_history("tok", room, adopt=True) is False             # really not there: nothing to do


def test_a_room_whose_marker_lacks_the_setting_is_left_alone_unless_it_is_adopted():
    calls = Calls()
    calls.state["!old:home.test"] = {MARK: {"household": "household"}, HIST: {"history_visibility": "shared"}}
    host = _host(calls)
    assert host.secure_history("tok", "!old:home.test") is False
    assert [m for m, _p, _b in calls.log] == ["GET"] and HIST not in calls.log[0][1]
    assert calls.state["!old:home.test"][HIST] == {"history_visibility": "shared"}
    assert host.secure_history("tok", "!old:home.test", adopt=True) is True              # a room of ours, never saved
    assert calls.state["!old:home.test"][HIST] == {"history_visibility": "invited"}
    assert calls.state["!old:home.test"][MARK] == {"household": "household", "history": "invited", "history_ok": True}


class Real(Server):
    """The server of the tests above, with the household's chat made by MatrixHost itself on a Calls server; the steps of
    making it, saving it and inviting to it go into ``order``."""

    def __init__(self, calls):
        super().__init__()
        self.calls, self.order = calls, []
        self.host = _host(calls)
        calls.hook0, calls.hook = calls.hook, self._note

    def _note(self, method, path, body):
        if path.endswith("/createRoom"):
            self.order.append("created")
        elif method == "PUT" and urllib.parse.quote(MARK, safe="") in path and body.get("history_ok"):
            self.order.append("confirmed")
        return self.calls.hook0(method, path, body) if self.calls.hook0 else None

    def household_room(self, token, name, invitees, household=""):
        room = self.host.household_room(token, name, invitees, household)
        self._levels(room)
        return room

    def _levels(self, room):
        self.levels[room] = copy.deepcopy(PRESET)
        self.members = {AGENT: {"membership": "join", "sender": "", "was": ""}}

    def find_household_room(self, token, household):
        room = self.host.find_household_room(token, household)
        if room and room not in self.levels:
            self._levels(room)
        return room

    def secure_history(self, token, room, adopt=False):
        return self.host.secure_history(token, room, adopt)

    def invite(self, token, room, user_id):
        self.order.append("invited")
        return super().invite(token, room, user_id)

    def room_state(self, token, room, kind, key=""):
        return super().room_state(token, room, kind, key) if room in self.levels and kind in (
            "m.room.power_levels", "m.room.name") else self.host.room_state(token, room, kind, key)


def _mx_of(bare):
    return bare["rt"].load("household")["matrix"]


def _saving(monkeypatch, s):
    real = hrp.save_home_room

    def save(*a, **k):
        s.order.append("saved")
        return real(*a, **k)
    monkeypatch.setattr(hrp, "save_home_room", save)


def test_a_new_chat_is_made_confirmed_saved_and_only_then_its_people_are_invited(bare, monkeypatch):
    s = Real(Calls())
    _saving(monkeypatch, s)
    [r] = bare["run"](s)
    room = _mx_of(bare)["home_room"]
    assert r["made"] is True and s.calls.state[room][MARK]["history_ok"] is True
    assert s.order == ["created", "confirmed", "saved", "invited", "invited", "invited"]
    assert sorted(s.invites) == [ALEX, KIM, SAM]
    assert s.calls.state[room][HIST] == {"history_visibility": "invited"}


def test_a_chat_whose_setting_is_refused_is_not_saved_nor_invited_to_and_the_same_room_is_used_next_time(bare):
    calls = Calls(keeps=False)
    s = Real(calls)
    [r] = bare["run"](s)
    assert r["state"] == "failed" and "history" in r["detail"]
    assert "home_room" not in _mx_of(bare) and s.invites == [] and len(calls.state) == 1
    for _ in range(2):                                                          # a pass costs one write at most
        calls.log.clear()
        bare["run"](s)
        assert len(calls.calls("PUT", HIST)) <= 1 and len(calls.state) == 1
    calls.keeps = True
    calls.log.clear()
    [r] = bare["run"](s)
    assert r["state"] != "failed" and len(calls.state) == 1 and len(calls.calls("PUT", HIST)) == 1
    assert _mx_of(bare)["home_room"] == "!new1:home.test" and sorted(s.invites) == [ALEX, KIM, SAM]


def test_a_chat_made_by_older_code_and_never_saved_gets_the_setting_before_it_is_adopted(bare):
    calls = Calls()
    calls.state["!old:home.test"] = {MARK: {"household": "household"}, HIST: {"history_visibility": "shared"}}
    s = Real(calls)
    [r] = bare["run"](s)
    assert _mx_of(bare)["home_room"] == "!old:home.test" and len(calls.state) == 1
    assert calls.state["!old:home.test"][HIST] == {"history_visibility": "invited"}
    assert calls.state["!old:home.test"][MARK]["history_ok"] is True and sorted(s.invites) == [ALEX, KIM, SAM]


@pytest.mark.parametrize("step", ["marker_read", "history_read", "marker_write", "create"])
def test_a_failing_server_at_any_step_means_not_saved_not_invited_and_state_failed(bare, step):
    """An error answer, a network error or an answer that is not JSON, at each step of confirming the setting."""
    import json
    import urllib.error
    calls = Calls()
    s = Real(calls)
    fails = [{"errcode": "M_UNKNOWN"}, urllib.error.URLError("down"), json.JSONDecodeError("not json", "", 0)]
    for fail in fails:
        calls.state.clear()
        bare["rt"].load("household")

        def hook(m, p, b, fail=fail):
            hit = {"marker_read": m == "GET" and MARK in p, "history_read": m == "GET" and HIST in p,
                   "marker_write": m == "PUT" and MARK in p, "create": p.endswith("/createRoom")}[step]
            if not hit:
                return None
            if isinstance(fail, Exception):
                raise fail
            return fail
        calls.hook0 = hook
        [r] = bare["run"](s)
        assert r["state"] == "failed" and s.invites == [] and "home_room" not in _mx_of(bare), (step, fail)


def test_two_reconciles_at_once_make_one_room(bare):
    """The first is held inside the server's createRoom until the second has asked the server for its rooms: without the
    lock the second looks, finds none and makes another."""
    calls = Calls()
    second_looked = threading.Event()
    seen = []

    def hook(method, path, body):
        if path.endswith("/joined_rooms"):
            seen.append(1)
            if len(seen) >= 2:
                second_looked.set()
        if path.endswith("/createRoom"):
            second_looked.wait(1.0)
        return None
    s = Real(calls)
    calls.hook0 = hook
    ts = [threading.Thread(target=bare["run"], args=(s,)) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(calls.state) == 1


def test_an_existing_saved_home_room_is_not_looked_at_for_history(home):
    s = Real(Calls())
    s.household_room = lambda *a, **k: pytest.fail("made")
    s.secure_history = lambda *a, **k: pytest.fail("looked at")
    home["run"](s)
    assert s.calls.log == []


# ── the household's set-up says it has invited people only once the reconcile has ─────────────────────────────────

def _setup(api, monkeypatch, mx):
    import gateway.auth.db as auth_db
    from gateway import household_agents as ha
    from tests.unit.test_households import FakeCalendar, add_kim
    monkeypatch.setattr(hrp, "schedule", lambda app, only=None, by=None: None)
    add_kim(api)
    api["call"]("POST", "/api/v2/households", {"name": "The Rivers"})
    api["call"]("PUT", "/api/v2/households/people/kim", {"household": "rivers"})
    mx.taken |= {"kim"}
    return ha.set_up(api["rt"], api["env"], "rivers", auth_db, matrix=mx, calendar=FakeCalendar())


def test_the_set_up_step_for_the_chat_is_told_after_the_people_were_invited(api, monkeypatch):
    from tests.unit.test_households import FakeMatrix
    order, mx = [], FakeMatrix()
    real_invite = mx.invite
    mx.invite = lambda *a: (order.append("invite"), real_invite(*a))[1]
    seen = []
    import gateway.household_agents as ha
    real_step = ha._step
    monkeypatch.setattr(ha, "_step", lambda steps, sid, state, detail="": (seen.append((sid, state, detail, list(order))), real_step(steps, sid, state, detail))[1])
    steps = _setup(api, monkeypatch, mx)
    room = next(s for s in steps if s["id"] == "room")
    assert (room["state"], room["detail"]) == ("ok", "People invited") and mx.invites == [KIM]
    assert [x for x in seen if x[0] == "room" and x[1] == "ok"] == [("room", "ok", "People invited", ["invite"])]


def test_the_set_up_step_for_the_chat_is_failed_when_the_people_could_not_be_invited(api, monkeypatch):
    from tests.unit.test_households import FakeMatrix
    mx = FakeMatrix()
    mx.refuse_invites = True
    room = next(s for s in _setup(api, monkeypatch, mx) if s["id"] == "room")
    assert room["state"] == "failed" and room["detail"] == "People not invited yet"
