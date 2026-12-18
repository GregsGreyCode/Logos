"""F38: adding a person safely (gateway/people.py, gateway/people_api.py, docs/people.md).

The invitation (single use, expiring, only its hash kept, never logged), the agent made from the
template outside the repo, the household agent learning about them, who-can-see-what, removing
someone into the graveyard and back, and the 30-day deletion. Docker, OpenShell, Matrix and the
calendar are fakes."""
import asyncio
import io
import json
import logging
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest
import yaml
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import gateway.auth.db as auth_db
from gateway import agent_runtime as ar
from gateway import calendar_host as ch
from gateway import people as pp
from gateway import people_api
from gateway.agent_runtime import AgentRuntime, Completed

REPO = Path(__file__).resolve().parents[2]


# ── fakes ────────────────────────────────────────────────────────────────────────────────────

class Volumes:
    """Docker volumes as {volume: {path: bytes}}; answers the commands AgentRuntime and People send."""

    def __init__(self):
        self.vols: dict = {}
        self.calls: list = []

    def run(self, argv, *, input=None, text=True):
        argv = list(argv)
        self.calls.append(argv)
        ok = lambda out=b"" if not text else "": Completed(0, out, "")          # noqa: E731
        if argv[:3] == ["docker", "volume", "inspect"]:
            return Completed(0 if argv[3] in self.vols else 1, "", "")
        if argv[:3] == ["docker", "volume", "create"]:
            self.vols.setdefault(argv[-1], {})
            return ok()
        if argv[:3] == ["docker", "volume", "rm"]:
            for v in argv[3:]:
                self.vols.pop(v, None)
            return ok()
        if argv[:2] == ["docker", "run"] and "-v" in argv:
            vol = argv[argv.index("-v") + 1].split(":")[0]
            files = self.vols.setdefault(vol, {})
            if "tar" in argv and "-czf" in argv:
                buf = io.BytesIO()
                with tarfile.open(fileobj=buf, mode="w:gz") as t:
                    for rel, data in files.items():
                        info = tarfile.TarInfo(rel)
                        info.size = len(data)
                        t.addfile(info, io.BytesIO(data))
                return Completed(0, buf.getvalue(), b"")
            if "tar" in argv and "-xzf" in argv:
                with tarfile.open(fileobj=io.BytesIO(input), mode="r:gz") as t:
                    for m in t.getmembers():
                        files[m.name] = t.extractfile(m).read()
                return Completed(0, b"", b"")
            if argv[-2:-1] == ["-c"] and "cat > /v/" in argv[-1]:       # put()
                rel = argv[-1].split("cat > /v/", 1)[1].split(" ", 1)[0]
                files[rel] = input.encode() if isinstance(input, str) else input
                return ok()
            if "cat" in argv and argv[-1].startswith("/v/"):              # get()
                rel = argv[-1][3:]
                return Completed(0, files[rel].decode(), "") if rel in files else Completed(1, "", "missing")
        return ok()

    def call(self, argv):
        return 0

    def http(self, *a, **k):
        raise OSError("no network in tests")

    def sleep(self, s):
        pass


class Runtime(AgentRuntime):
    """The real definitions code (private folder, overlays, household members); `up`, `down` and the
    phase are pretend."""

    def __init__(self, repo, env):
        super().__init__(repo, Volumes(), env=env)
        self.ups, self.downs, self.phases_ = [], [], {}

    def up(self, name, load_model=True):
        assert load_model is False                       # the People flow never touches the model server
        self.load(name)
        for vol in ar.volumes(name):                     # as the real `up` does first
            self.ensure_volume(vol)
        self.ups.append(name)
        self.phases_[name] = "Ready"
        return 0

    def down(self, name):
        self.downs.append(name)
        self.phases_.pop(name, None)

    def phase(self, name):
        return self.phases_.get(name, "Missing")


class Matrix:
    server = "home.test"

    def __init__(self):
        self.people, self.rooms, self.closed, self.agents = {}, [], [], []
        self.taken = {"gary"}

    def settings(self):
        return {"MATRIX_SERVER_NAME": self.server}

    def user_id(self, local):
        return f"@{local}:{self.server}"

    def available(self, local):
        return local not in self.taken and local not in self.people

    def register_person(self, local, password, display_name=""):
        self.people[local] = password
        return self.user_id(local)

    def agent_login(self, name, current):
        self.agents.append(name)
        return {"MATRIX_ACCESS_TOKEN": f"tok-{name}", "MATRIX_USER_ID": self.user_id(f"{name}-agent"),
                "MATRIX_DEVICE_ID": "D", "MATRIX_PASSWORD": "pw"}

    def direct_room(self, token, creator, invitee):
        self.rooms.append((token, creator, invitee))
        return "!dm:home.test"

    def set_display_name(self, user_id, token, name):
        (self.__dict__.setdefault("named", [])).append((user_id, name, len(self.rooms)))
        return True

    def deactivate(self, local, sleep=None):
        self.closed.append(local)
        return "done"


class Calendar:
    def __init__(self):
        self.people, self.removed, self.restored, self.purged = {}, [], [], []

    def running(self):
        return True

    def add_person(self, name, display_name="", password=""):
        assert password                                  # the person's own, never a file
        self.people[name] = password

    def remove_person(self, name):
        self.removed.append(name)
        return f"{name}:$2b$12$hash"

    def restore_person(self, line):
        self.restored.append(line)

    def purge_person(self, name):
        self.purged.append(name)


HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["gary"],
             "image": "logos-agent:0.23.1", "soul": "souls/household/soul.md", "policy": "infra/agent-image/policy.yaml",
             "timezone": "Europe/London",
             "calendar": {"enabled": True, "free_busy": {"gary": "Gary"}},
             "matrix": {"enabled": True, "allowed_users": []},
             "model": {"provider": "lmstudio", "base_url": "http://192.0.2.117:1234/v1", "default": "qwen/q",
                       "context_length": 65536, "gateway": True}}
GARY = {"name": "gary", "display_name": "Gary's agent", "owners": ["gary"], "image": "logos-agent:0.23.1",
        "calendar": {"enabled": True, "person": "gary"}, "model": {"provider": "lmstudio", "default": "qwen/q"}}


@pytest.fixture
def world(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    (repo / "agents" / "household.yaml").write_text(yaml.safe_dump(HOUSEHOLD))
    (repo / "agents" / "household.local.yaml").write_text(yaml.safe_dump({"matrix": {"allowed_users": ["@gary:home.test"]}}))
    (repo / "agents" / "gary.yaml").write_text(yaml.safe_dump(GARY))
    env = {"HOME": str(tmp_path / "home"), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    rt = Runtime(repo, env)
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    auth_db.init_db(tmp_path / "db")
    auth_db.create_user("g@example.org", "gary", "x", role="admin", display_name="Gary")
    mx, cal = Matrix(), Calendar()
    clock = {"now": 1_800_000_000.0}
    mgr = pp.People(rt, auth_db, matrix=lambda r: mx, calendar=lambda r: cal, now=lambda: clock["now"])
    monkeypatch.setattr(pp.People, "refresh_services", lambda self: [])
    return {"rt": rt, "mx": mx, "cal": cal, "mgr": mgr, "repo": repo, "env": env, "clock": clock, "tmp": tmp_path}


OPTS = {"chat": True, "calendar": True, "household": True, "email": True}


def add_ann(world, opts=OPTS):
    user = auth_db.create_user("ann@example.org", "ann", "x", display_name="Ann", status="pending")
    auth_db.update_user(user["id"], status="active")
    world["mgr"].accept_accounts("ann", "Ann", "a long password", opts)
    world["rt"].phases_["household"] = "Ready"
    return world["mgr"].set_up_agent("ann", "Ann", opts)


# ── names ────────────────────────────────────────────────────────────────────────────────────

def test_names_that_are_something_else_are_refused(world):
    rt = world["rt"]
    for bad in ("Ann", "a", "household", "gary-agent", "logos-admin", "logosx", "dev", "1ann", "an n", "x" * 32):
        assert pp.check_new_person(bad, "Ann", "", rt, auth_db), bad
    assert "already signs in" in pp.check_new_person("gary", "Gary", "", rt, auth_db)
    assert pp.check_new_person("ann", "Ann", "not-an-email", rt, auth_db)
    assert pp.check_new_person("ann", "", "", rt, auth_db)
    rt.runner.vols["logos-brain-ann"] = {}                  # an old agent's storage is never taken over
    assert "still has its storage" in pp.check_new_person("ann", "Ann", "", rt, auth_db)
    del rt.runner.vols["logos-brain-ann"]
    assert pp.check_new_person("ann", "Ann", "ann@example.org", rt, auth_db) is None
    assert pp.slug("Anne-Marie Dupré") == "anne-marie" and pp.slug("Élodie") == "elodie"


def test_tokens_are_long_and_only_hashes_are_kept():
    t = pp.new_token()
    assert len(t) >= 43 and pp.hash_token(t) != t and len(pp.hash_token(t)) == 64
    assert pp.password_problem("short") and pp.password_problem(" padded password ") and not pp.password_problem("a long password")


# ── the definition: outside the repo, read by the runtime ───────────────────────────────────────

def test_the_new_agent_is_defined_outside_the_repo_and_joins_the_household(world):
    rt, repo = world["rt"], world["repo"]
    steps = add_ann(world)
    assert [s["state"] for s in steps] == ["ok"] * 7, steps
    path = ar.private_agents_dir(world["env"]) / "ann.yaml"
    assert path.exists() and not (repo / "agents" / "ann.yaml").exists()        # never in the public repo
    assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700
    assert "ann" in rt.defined() and rt.is_private("ann") and not rt.is_private("gary")
    ann = rt.load("ann")
    assert ann["owners"] == ["ann"] and ann["display_name"] == "Ann's agent"
    assert ann["matrix"]["allowed_users"] == ["@ann:home.test"] and ann["matrix"]["home_room"] == "!dm:home.test"
    assert ann["calendar"] == {"enabled": True, "person": "ann"} and ann["mail"] == {"enabled": True, "person": "ann"}
    assert ann["model"]["base_url"] == HOUSEHOLD["model"]["base_url"]           # copied from the household agent
    assert "house" not in ann and "speaker_voice" not in ann
    # The Claude advisor starts off (5 Dec), with the person already set so switching it on is one change; never the admin.
    from gateway import advisor_host
    assert ann["advisor"] == {"enabled": False, "person": "ann"} and not advisor_host.uses_advisor(ann)
    assert advisor_host.uses_advisor(dict(ann, advisor=dict(ann["advisor"], enabled=True)))
    assert advisor_host.admin_of({"ann": ann}) == ""
    house = rt.load("household")
    assert house["owners"] == ["gary", "ann"]
    assert house["matrix"]["allowed_users"] == ["@gary:home.test", "@ann:home.test"]
    assert house["calendar"]["free_busy"] == {"gary": "Gary", "ann": "Ann"}
    assert rt.ups == ["ann", "household"]                                        # the household agent restarted
    # Accounts made with the password they chose; the agent's chat account made before its first start.
    assert world["mx"].people == {"ann": "a long password"} and world["cal"].people == {"ann": "a long password"}
    assert world["mx"].rooms == [("tok-ann", "@ann-agent:home.test", "@ann:home.test")]
    # 13 Dec: named before the chat is made, so its invitation shows the agent's name, not "ann-agent".
    assert world["mx"].named == [("@ann-agent:home.test", "Ann's agent \U0001F916", 0)]
    env =rt.runner.vols["logos-home-ann"][".env"].decode()
    # E7: the agent's chat login secrets are kept on the host, never in its home volume.
    assert "LOGOS_MATRIX_ACCESS_TOKEN" not in env and "LOGOS_MATRIX_USER_ID=@ann-agent:home.test" in env
    from gateway import agent_secrets
    assert agent_secrets.load(world["env"], "ann")["LOGOS_MATRIX_ACCESS_TOKEN"] == "tok-ann"
    # Running it again keeps what is done.
    again = world["mgr"].set_up_agent("ann", "Ann", OPTS)
    assert all(s["state"] == "ok" for s in again) and world["mx"].agents == ["ann"]


def test_household_left_alone_when_not_asked_or_not_running(world):
    steps = add_ann(world, {**OPTS, "household": False})
    assert world["rt"].load("household")["owners"] == ["gary"]
    assert next(s for s in steps if s["id"] == "household")["state"] == "skipped"
    world["rt"].phases_.pop("household")
    user = auth_db.create_user("bo@example.org", "bo", "x", display_name="Bo")
    world["mgr"].accept_accounts("bo", "Bo", "a long password", OPTS)
    steps = world["mgr"].set_up_agent("bo", "Bo", OPTS)
    assert "next start" in next(s for s in steps if s["id"] == "household")["detail"]
    assert world["rt"].ups == ["ann", "bo"]                                      # not started where it was not running
    assert user


def test_a_failed_chat_account_still_gives_them_an_agent(world):
    world["mx"].register_person = lambda *a: (_ for _ in ()).throw(RuntimeError("server down"))
    steps = add_ann(world)
    by = {s["id"]: s for s in steps}
    assert by["chat"]["state"] == "failed" and "server down" in by["chat"]["detail"]
    assert by["room"]["state"] == "skipped" and by["agent"]["state"] == "ok"
    assert "matrix" not in world["rt"].load("ann")


def test_up_can_leave_the_model_server_alone():
    src = Path(ar.__file__).read_text()
    assert src.count("self.ensure_model(") == 1                              # one call, behind the flag
    assert "if load_model:\n            self.ensure_model(" in src


# ── who can see what ───────────────────────────────────────────────────────────────────────────

def test_visibility(world):
    add_ann(world)
    rt = world["rt"]
    agents = {n: rt.load(n) for n in rt.defined()}
    v = pp.visibility("ann", agents, {"ann": "Ann", "gary": "Gary"})
    assert v["own_agent"] == "ann"
    assert [u["name"] for u in v["uses"]] == ["ann", "household"]
    assert next(u for u in v["uses"] if u["name"] == "household")["shared_with"] == ["Gary"]
    seen = {s["what"]: s["who"] for s in v["seen_by"]}
    assert seen["Ann's agent: its chats and its brain"] == ["Ann"]
    # The people of their household read and change it on the Calendar screen (calendar_host.py: view-* links are read only, within one household).
    assert seen["Their own calendar"] == ["Gary: read and change"]
    assert not any("read only" in w for s in v["seen_by"] for w in s["who"])
    # Walls: Gary in another household, or in none, does not see it.
    assert pp.visibility("ann", agents, {}, {"ann": "household", "gary": "rivers"})["seen_by"][1]["who"] == ["ann only, not shared"]  # names unknown here: the username
    assert pp.visibility("ann", agents, {}, {"gary": "household"})["seen_by"][1]["who"] == ["ann only, not shared"]  # names unknown here: the username
    assert pp.visibility("ann", agents, {"gary": "Gary"}, None)["seen_by"][1]["who"] == ["Gary: read and change"]
    assert any("email" in r.lower() for r in v["reach"])
    g = pp.visibility("gary", agents, {"ann": "Ann", "gary": "Gary"})
    assert [u["name"] for u in g["uses"]] == ["gary", "household"]


# ── removing, restoring, deleting for good ─────────────────────────────────────────────────────

def test_remove_keeps_a_backup_then_restore_brings_everything_back(world):
    rt, mgr = world["rt"], world["mgr"]
    add_ann(world)
    rt.runner.vols["logos-brain-ann"]["people/gary.md"] = b"# Gary\n"
    home_before = dict(rt.runner.vols["logos-home-ann"])
    assert mgr.removable("gary")                                                 # set up by hand: not from here
    meta = mgr.remove("ann", "usr_admin")
    user = auth_db.get_user_by_username("ann")
    assert user["status"] == "suspended"
    assert "logos-home-ann" not in rt.runner.vols and "logos-brain-ann" not in rt.runner.vols
    assert "ann" not in rt.defined() and rt.downs == ["ann"]
    assert rt.load("household")["owners"] == ["gary"]                            # off the household agent
    assert world["cal"].removed == ["ann"]
    grave = mgr.graveyard.root / "ann"
    assert grave.stat().st_mode & 0o777 == 0o700
    for f in ("meta.json", "home.tar.gz", "brain.tar.gz", "definition.yaml", "calendar-account"):
        assert (grave / f).stat().st_mode & 0o777 == 0o600, f
    assert meta["delete_after"] - meta["removed_at"] == 30 * 86400
    with pytest.raises(pp.PeopleError):
        mgr.remove("ann", "usr_admin")
    # Restore within the 30 days.
    out = mgr.restore("ann")
    assert out["notes"] == []
    assert rt.runner.vols["logos-brain-ann"]["people/gary.md"] == b"# Gary\n"
    assert rt.runner.vols["logos-home-ann"] == home_before
    assert auth_db.get_user_by_username("ann")["status"] == "active"
    assert "ann" in rt.defined() and rt.load("household")["owners"] == ["gary", "ann"]
    assert world["cal"].restored == ["ann:$2b$12$hash"] and not grave.exists()


def test_removing_someone_deletes_every_mailbox_login_of_theirs(world):
    """Found removing a real person (10 Dec): the removal asked for one mailbox without saying which, which failed,
    so the sign-ins to their mail stayed on the disk and the removal only noted an error."""
    from gateway import mail_host
    add_ann(world)
    for address in ("ann@example.org", "ann@example.net"):
        mail_host.save_box(world["env"], "ann", {"kind": "imap", "address": address, "host": "mail.example.org", "password": "x"})
    mail_host.save_box(world["env"], "gary", {"kind": "imap", "address": "gary@example.org", "host": "mail.example.org", "password": "x"})
    assert len(mail_host.boxes_of(world["env"], "ann")) == 2
    meta = world["mgr"].remove("ann", "usr_admin")
    assert mail_host.boxes_of(world["env"], "ann") == [] and len(mail_host.boxes_of(world["env"], "gary")) == 1
    assert meta["notes"] == ["their mailbox login was deleted; they connect it again after a restore"]


def test_remove_and_restore_restart_every_household_agent_of_theirs(world):
    """Two households (F50): someone in the second household's agent, removed and restored, restarts that agent (not
    only the first household's)."""
    from gateway import households as hh
    rt, mgr, repo = world["rt"], world["mgr"], world["repo"]
    (repo / "agents" / "household-rivers.yaml").write_text(yaml.safe_dump(
        {**HOUSEHOLD, "name": "household-rivers", "household_id": "rivers", "owners": ["gary"]}))
    hh.write(world["env"], {"households": [{"id": "household", "name": "Household", "agent": "household", "addons": {}},
                                           {"id": "rivers", "name": "The Rivers", "agent": "household-rivers", "addons": {}}],
                            "people": {"ann": "rivers"}})
    add_ann(world, {**OPTS, "household": False})
    assert "ann" in rt.load("household-rivers")["owners"] and "ann" not in rt.load("household")["owners"]
    assert mgr.household_agents_of("ann") == ["household-rivers"]
    rt.phases_["household-rivers"] = "Ready"
    rt.ups.clear()
    meta = mgr.remove("ann", "usr_admin")
    assert meta["household_agents"] == ["household-rivers"]
    assert rt.ups == ["household-rivers"]                       # not the first household's agent
    rt.ups.clear()
    mgr.restore("ann")
    assert rt.ups == ["ann", "household-rivers"]


def test_a_removal_from_before_restores_into_the_first_household_agent(world):
    rt, mgr = world["rt"], world["mgr"]
    add_ann(world)
    meta = mgr.remove("ann", "usr_admin")
    assert meta["household_agents"] == ["household"]
    meta.pop("household_agents")                                # as written before several households
    mgr._write_meta("ann", meta)
    rt.ups.clear()
    mgr.restore("ann")
    assert rt.ups == ["ann", "household"]


def test_after_30_days_everything_is_deleted(world, monkeypatch):
    from gateway import agent_secrets
    rt, mgr, clock = world["rt"], world["mgr"], world["clock"]
    add_ann(world)
    secrets_file = agent_secrets.store_path(world["env"], "ann")
    assert secrets_file.is_file()                               # its chat password, kept on this machine
    dropped = []
    monkeypatch.setattr(rt, "drop_providers", lambda name, keep=(): dropped.append(name) or [])
    mgr.remove("ann", "usr_admin")
    clock["now"] += 29 * 86400
    assert mgr.purge_due() == [] and mgr.graveyard.get("ann")
    assert secrets_file.is_file() and dropped == []             # a restore starts the agent with them
    clock["now"] += 2 * 86400
    done = mgr.purge_due()
    assert [d["username"] for d in done] == ["ann"] and done[0]["notes"] == []
    assert not secrets_file.exists() and dropped == ["ann"]     # 10 Dec: they stayed on the disk for good
    assert not (mgr.graveyard.root / "ann").exists()
    assert auth_db.get_user_by_username("ann") is None
    assert world["cal"].purged == ["ann"] and world["mx"].closed == ["ann", "ann-agent"]


def test_a_backup_that_does_not_read_back_deletes_nothing(world):
    rt, mgr = world["rt"], world["mgr"]
    add_ann(world)
    real = rt.runner.run

    def broken(argv, *, input=None, text=True):
        if "-czf" in argv:
            return Completed(0, b"not a tarball", b"")
        return real(argv, input=input, text=text)
    rt.runner.run = broken
    with pytest.raises(pp.PeopleError, match="does not read back"):
        mgr.remove("ann", "usr_admin")
    assert "logos-home-ann" in rt.runner.vols and "ann" in rt.defined()


def test_a_removal_that_stops_at_the_backup_leaves_them_as_they_were(world):
    # 7 Dec: they were left suspended with their agent stopped and nothing to restore from.
    rt, mgr = world["rt"], world["mgr"]
    add_ann(world)
    real = rt.runner.run

    def full_disk(argv, *, input=None, text=True):
        if "-czf" in argv:
            return Completed(1, b"", b"tar: write error: No space left on device")
        return real(argv, input=input, text=text)
    rt.runner.run = full_disk
    rt.ups.clear()
    with pytest.raises(pp.PeopleError, match="nothing was deleted.*signed out everywhere: they sign in again"):
        mgr.remove("ann", "usr_admin")                               # and it says what did change: their sessions
    assert auth_db.get_user_by_username("ann")["status"] == "active"
    assert rt.downs[-1] == "ann" and rt.ups == ["ann"] and rt.phase("ann") == "Ready"      # started again
    assert mgr.graveyard.get("ann") is None and not (mgr.graveyard.root / "ann").exists()
    assert "logos-home-ann" in rt.runner.vols and "ann" in rt.defined()
    rt.runner.run = real                                             # and Remove works once the disk has room
    assert mgr.remove("ann", "usr_admin")["files"]["home.tar.gz"]
    assert auth_db.get_user_by_username("ann")["status"] == "suspended"


def test_someone_deleted_for_good_leaves_the_households_file(world):
    # 7 Dec: the next person invited under that username was in their household, and one of its household admins.
    from gateway import households as hh
    rt, env, mgr, clock = world["rt"], world["env"], world["mgr"], world["clock"]
    add_ann(world)
    agents = {n: rt.load(n) for n in rt.defined()}
    data = hh.materialise(env, agents)
    rivers = hh.create(data, "The Rivers")
    hh.move(data, "ann", rivers)
    hh.set_admin(data, rivers, "ann", True, hh.homes_of(data, agents))
    hh.write(env, data)
    mgr.remove("ann", "usr_admin")
    assert hh.read(env)["people"] == {"ann": rivers} and hh.admins_of(hh.read(env), rivers) == ["ann"]   # kept for a restore
    clock["now"] += 31 * 86400
    assert mgr.purge_due() == [{"username": "ann", "notes": []}]
    assert hh.read(env)["people"] == {} and hh.admin_households(hh.read(env), "ann") == []


def test_a_second_run_places_them_in_the_household_the_first_could_not(world):
    # 7 Dec: the definition was written before the join failed, so the retry kept it, never joined and said all was well.
    from gateway import households as hh
    rt, env, mgr = world["rt"], world["env"], world["mgr"]
    user = auth_db.create_user("ann@example.org", "ann", "x", display_name="Ann", status="pending")
    auth_db.update_user(user["id"], status="active")
    opts = {"chat": True, "calendar": True, "household": True, "household_id": "rivers", "email": True}
    mgr.accept_accounts("ann", "Ann", "a long password", opts)
    steps = {s["id"]: s for s in mgr.set_up_agent("ann", "Ann", opts)}       # the household was deleted meanwhile
    assert steps["definition"]["state"] == "failed" and "no such household" in steps["definition"]["detail"]
    assert steps["agent"]["state"] == "skipped" and "ann" not in rt.defined() and rt.ups == []
    agents = {n: rt.load(n) for n in rt.defined()}
    data = hh.materialise(env, agents)
    hh.create(data, "The Rivers")
    hh.write(env, data)
    steps = {s["id"]: s for s in mgr.set_up_agent("ann", "Ann", opts)}
    assert steps["definition"]["state"] == "ok" and steps["agent"]["state"] == "ok"
    assert hh.homes(env, {n: rt.load(n) for n in rt.defined()})["ann"] == "rivers"
    # A definition from an earlier run, and their place lost: the next run puts them back.
    data = hh.read(env)
    del data["people"]["ann"]
    hh.write(env, data)
    before = hh.path(env).read_text()
    steps = {s["id"]: s for s in mgr.set_up_agent("ann", "Ann", opts)}
    assert steps["definition"]["detail"] == "Kept from before" and hh.read(env)["people"]["ann"] == "rivers"
    stamp = hh.path(env).stat().st_mtime_ns
    mgr.set_up_agent("ann", "Ann", opts)                                     # placed already: nothing is written
    assert hh.path(env).stat().st_mtime_ns == stamp and before != hh.path(env).read_text()


# ── the calendar's own part (runs the real setup script on a folder) ───────────────────────────

def test_calendar_remove_and_purge(tmp_path):
    root = tmp_path / "radicale"
    (root / "etc").mkdir(parents=True)
    (root / "etc" / "users").write_text("ann:$2b$a\ngary:$2b$g\nlogos-service:$2b$04$s\n")
    (root / "etc" / "service-password").write_text("pw\n")
    top = root / "collections" / "collection-root"
    for p in ("ann", "gary"):
        (top / p / "personal").mkdir(parents=True)
    (top / "gary" / "view-ann").symlink_to("../ann/personal")

    def run(**req):
        base = {"config": "", "rights": "", "gitignore": "", "busyview": ch.BUSYVIEW_FILE.read_text(), "shared_props": "{}", "add": None, "service": "logos-service"}
        out = subprocess.run([sys.executable, "-c", ch.SETUP, str(root)], input=json.dumps({**base, **req}),
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out.strip().splitlines()[-1])
    found = run(remove="ann")
    assert found["people"] == ["gary"] and found["removed"] == "ann:$2b$a"
    assert not os.path.lexists(top / "gary" / "view-ann") and (top / "ann" / "personal").is_dir()   # kept
    found = run(add={"name": "ann", "hash": "$2b$a", "props": "{}"})                           # restored
    assert found["people"] == ["ann", "gary"] and os.path.lexists(top / "gary" / "view-ann")
    run(purge="ann")
    assert not (top / "ann").exists() and not os.path.lexists(top / "gary" / "view-ann")


# ── the endpoints ───────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def api(world, monkeypatch):
    from gateway.auth.middleware import auth_middleware
    from gateway.auth.tokens import issue_access_token
    monkeypatch.setenv("LOGOS_JWT_SECRET", "test-secret-" + "x" * 32)
    people_api.check_rate_limit.__globals__["_rate_store"].clear()
    admin = auth_db.get_user_by_username("gary")
    member = auth_db.create_user("b@example.org", "bela", "x", display_name="Béla")

    class Backend:
        runtime = world["rt"]

    def call(method, path, body=None, who=admin, csrf=True, raw=None, sv=None):
        async def flow():
            app = web.Application(middlewares=[auth_middleware])
            app["sandbox_backend"] = Backend()
            app["people_factory"] = lambda: world["mgr"]
            people_api.register(app)
            async with TestClient(TestServer(app)) as client:
                cookies = {"csrf_token": "c"}
                if who:
                    row = auth_db.get_user_by_id(who["id"]) or {}       # a session as now (sv: one from before)
                    cookies["access_token"] = issue_access_token(who["id"], who["email"], row.get("role") or who["role"],
                                                                 row.get("session_version") or 0 if sv is None else sv)
                client.session.cookie_jar.update_cookies(cookies)
                headers = {"X-CSRF-Token": "c"} if csrf else {}
                kw = {"json": body} if body is not None else ({"data": raw, "headers": {**headers, "Content-Type": "text/plain"}} if raw else {})
                r = await client.request(method, path, headers=headers, **kw) if "headers" not in kw else \
                    await client.request(method, path, **kw)
                data = await r.json(content_type=None) if r.content_type == "application/json" else await r.text()
                jobs = app.get("people_jobs") or {}
                for _kind, task in jobs.values():
                    await task
                return r.status, data, r.cookies
        return asyncio.run(flow())
    return {"call": call, "admin": admin, "member": member, "world": world}


def invite(api, **over):
    body = {"display_name": "Ann", "username": "ann", "email": "ann@example.org", "days": 7,
            "chat": True, "calendar": True, "household": True, "email_read": True, **over}
    return api["call"]("POST", "/api/v2/people", body)


def test_only_an_admin_invites_and_csrf_is_checked(api):
    assert invite(api)[0] == 201
    call = api["call"]
    body = {"display_name": "Bo", "username": "bo"}
    assert call("POST", "/api/v2/people", body, who=api["member"])[0] == 403
    assert call("POST", "/api/v2/people", body, csrf=False)[0] == 403
    assert call("POST", "/api/v2/people", body, who=None)[0] == 401
    assert call("GET", "/api/v2/people/audit", who=api["member"])[0] == 403
    assert call("GET", "/api/v2/people/ann", who=api["member"])[0] == 403          # the People screen: admins only (4 Dec)
    assert call("GET", "/api/v2/people/bela", who=api["member"])[0] == 403         # their own page too
    assert call("GET", "/api/v2/people", who=api["member"])[0] == 403
    assert call("GET", "/api/v2/people", who=None)[0] == 401
    assert call("POST", "/api/v2/people/ann/remove", {"confirm": "ann"}, who=api["member"])[0] == 403


def test_the_invitation_works_once_and_the_secret_is_never_kept_or_logged(api, caplog):
    caplog.set_level(logging.DEBUG)
    code, out, _ = invite(api)
    token = out["token"]
    stored = auth_db.latest_invite(auth_db.get_user_by_username("ann")["id"])
    assert stored["token_hash"] == pp.hash_token(token) and token not in json.dumps(stored)
    assert auth_db.get_user_by_username("ann")["status"] == "pending"
    call = api["call"]
    code, who, _ = call("POST", "/auth/invite/check", {"token": token}, who=None, csrf=False)
    assert code == 200 and who["display_name"] == "Ann" and who["invited_by"] == "Gary"
    assert who["chat_id"] == "@ann:home.test" and who["calendar"] is True
    assert call("POST", "/auth/invite/check", {"token": token + "x"}, who=None, csrf=False)[0] == 410
    assert call("POST", "/auth/invite/accept", {"token": token, "password": "short"}, who=None, csrf=False)[0] == 400
    assert call("POST", "/auth/invite/accept", raw=json.dumps({"token": token, "password": "a long password"}),
                who=None, csrf=False)[0] == 415                                    # JSON only
    code, done, cookies = call("POST", "/auth/invite/accept", {"token": token, "password": "a long password"},
                               who=None, csrf=False)
    assert code == 200 and "access_token" in cookies
    assert auth_db.get_user_by_username("ann")["status"] == "active"
    # A new person: their first page opens the first-run setup (docs/onboarding.md). Whoever was here before is not marked.
    ann_prefs = json.loads(auth_db.get_user_settings(auth_db.get_user_by_username("ann")["id"])["ui_prefs"] or "{}")
    gary_prefs = json.loads(auth_db.get_user_settings(auth_db.get_user_by_username("gary")["id"])["ui_prefs"] or "{}")
    assert ann_prefs.get("onboarded") == "todo" and "onboarded" not in gary_prefs
    assert call("POST", "/auth/invite/accept", {"token": token, "password": "another long one"},
                who=None, csrf=False)[0] == 410                                    # once
    steps = {s["id"]: s["state"] for s in auth_db.get_people_setup("ann")}
    assert steps == {k: "ok" for k in ("account", "chat", "calendar", "definition", "room", "agent", "household")}
    logged = caplog.text + json.dumps(auth_db.list_audit(limit=50))
    assert token not in logged and "a long password" not in logged


def test_an_expired_or_renewed_link_cannot_be_used(api):
    code, out, _ = invite(api)
    call = api["call"]
    code, new, _ = call("POST", "/api/v2/people/ann/invite", {"days": 3})
    assert code == 200 and new["token"] != out["token"]
    assert call("POST", "/auth/invite/check", {"token": out["token"]}, who=None, csrf=False)[0] == 410
    assert call("POST", "/auth/invite/check", {"token": new["token"]}, who=None, csrf=False)[0] == 200
    with auth_db._conn() as conn:
        conn.execute("UPDATE invites SET expires_at = ?", (int(time.time()) - 1,))
    assert call("POST", "/auth/invite/accept", {"token": new["token"], "password": "a long password"},
                who=None, csrf=False)[0] == 410
    code, page, _ = call("GET", "/api/v2/people/ann")
    assert page["state"] == "invite_expired"
    assert call("DELETE", "/api/v2/people/ann/invite")[0] == 200
    assert auth_db.get_user_by_username("ann") is None


def test_a_taken_chat_name_is_refused_before_anything_is_made(api):
    api["world"]["mx"].taken.add("ann")
    code, out, _ = invite(api)
    assert code == 400 and "chat server" in out["message"] and auth_db.get_user_by_username("ann") is None
    assert invite(api, chat=False)[0] == 201


def test_a_removed_person_is_signed_out_at_once_and_can_be_restored(api):
    call = api["call"]
    token = invite(api)[1]["token"]
    call("POST", "/auth/invite/accept", {"token": token, "password": "a long password"}, who=None, csrf=False)
    ann = auth_db.get_user_by_username("ann")
    assert call("GET", "/api/v2/me/people", who=ann)[0] == 200                       # signed in
    assert call("GET", "/api/v2/people/ann", who=ann)[0] == 403                       # no People page, not even their own
    code, page, _ = call("GET", "/api/v2/people/ann")
    assert page["removable"] is True and page["visibility"]["own_agent"] == "ann"
    assert call("GET", "/api/v2/people/gary")[1]["removable"] is False              # yourself
    assert call("POST", "/api/v2/people/ann/remove", {"confirm": "nope"})[0] == 400
    assert call("POST", "/api/v2/people/ann/remove", {"confirm": "ann"})[0] == 202
    assert call("GET", "/api/v2/me/people", who=ann)[0] == 401                       # their session stops now
    code, listing, _ = call("GET", "/api/v2/people")
    assert [p["username"] for p in listing["removed"]] == ["ann"]
    assert "ann" not in [p["username"] for p in listing["people"]]
    assert call("GET", "/api/v2/people/ann")[1]["removed"]["by"] == "Gary"
    assert call("POST", "/api/v2/people/ann/restore", {})[0] == 202
    assert call("GET", "/api/v2/me/people", who=ann)[0] == 200
    actions = [a["action"] for a in call("GET", "/api/v2/people/audit")[1]["actions"]]
    assert actions[:4] == ["person_restored", "person_removed", "invite_accepted", "person_invited"]


def test_members_get_names_only_of_their_household(api, monkeypatch):
    """GET /api/v2/me/people (4 Dec): what a member's screens need (names for chat invites, the feed, the Advisor),
    nothing of the People screen; whoever manages Logos gets everyone."""
    call = api["call"]
    assert call("GET", "/api/v2/me/people", who=None)[0] == 401
    auth_db.create_user("c@example.org", "cleo", "x", display_name="Cléo")
    monkeypatch.setattr(people_api, "_homes", lambda runtime, agents: None)
    code, out, _ = call("GET", "/api/v2/me/people", who=api["member"])
    assert code == 200 and out["people"][0] == {"username": "bela", "display_name": "Béla", "is_you": True}
    assert {p["username"] for p in out["people"]} == {"bela", "gary", "cleo"}          # no households: everyone
    assert all(set(p) == {"username", "display_name", "is_you"} for p in out["people"])
    monkeypatch.setattr(people_api, "_homes", lambda runtime, agents: {"bela": "h1", "gary": "h1", "cleo": "h2"})
    assert {p["username"] for p in call("GET", "/api/v2/me/people", who=api["member"])[1]["people"]} == {"bela", "gary"}
    assert {p["username"] for p in call("GET", "/api/v2/me/people")[1]["people"]} == {"bela", "gary", "cleo"}


def test_the_invite_page_keeps_the_secret_out_of_addresses(api):
    code, html, _ = api["call"]("GET", "/invite", who=None, csrf=False)
    assert code == 200 and "history.replaceState" in html and "location.hash" in html
    assert "/auth/invite/accept" in html and "no-referrer" in html


# ── a person's role and password (4 Dec) ───────────────────────────────────────────────────────

def _accepted_ann(api):
    token = invite(api)[1]["token"]
    api["call"]("POST", "/auth/invite/accept", {"token": token, "password": "a long password"}, who=None, csrf=False)
    return auth_db.get_user_by_username("ann")


def _told(world, who):
    from gateway import account_notices as an
    return [n["title"] for n in an.notifications_for(who, env=world["rt"].env)]


def test_whoever_manages_logos_changes_roles_but_never_leaves_none(api):
    call, gary = api["call"], api["admin"]
    ann = _accepted_ann(api)
    assert call("PUT", "/api/v2/people/ann/role", {"role": "admin"}, who=api["member"])[0] == 403    # a member
    assert call("PUT", "/api/v2/people/ann/role", {"role": "admin"}, csrf=False)[0] == 403         # CSRF
    assert call("PUT", "/api/v2/people/ann/role", {"role": "owner"})[0] == 400
    # The last Logos admin cannot be made an ordinary member, not even by himself.
    code, out, _ = call("PUT", "/api/v2/people/gary/role", {"role": "user"})
    assert code == 409 and out["error"] == "last_admin" and "You are the last Logos admin" in out["message"]
    page = call("GET", "/api/v2/people/gary")[1]
    assert page["last_admin"] is True and page["can"]["role"] is True and page["can"]["password_reset"] is False
    # Ann becomes a Logos admin at once: her old access token is turned away, her refresh token still works.
    assert call("GET", "/api/v2/me/people", who=ann)[0] == 200
    before = auth_db.get_user_by_id(ann["id"]).get("session_version") or 0
    code, out, _ = call("PUT", "/api/v2/people/ann/role", {"role": "admin"})
    assert code == 200 and out["changed"] is True and auth_db.get_user_by_username("ann")["role"] == "admin"
    assert call("GET", "/api/v2/me/people", who=ann, sv=before)[0] == 401              # the token from before
    assert call("GET", "/api/v2/me/people", who=ann)[0] == 200                       # a new one
    assert _told(api["world"], "ann") == ["Gary made you a Logos admin"]
    assert call("PUT", "/api/v2/people/ann/role", {"role": "admin"})[1]["changed"] is False
    # Two Logos admins: Gary may step down himself; then Ann is the last one.
    ann = auth_db.get_user_by_username("ann")
    assert call("PUT", "/api/v2/people/gary/role", {"role": "user"})[0] == 200
    assert _told(api["world"], "gary") == []                                     # not told of his own change
    gary = auth_db.get_user_by_username("gary")
    assert call("PUT", "/api/v2/people/ann/role", {"role": "user"}, who=gary)[0] == 403   # no longer a Logos admin
    code, out, _ = call("PUT", "/api/v2/people/ann/role", {"role": "user"}, who=ann)
    assert code == 409 and "You are the last" in out["message"]
    actions = [a["action"] for a in call("GET", "/api/v2/people/audit", who=ann)[1]["actions"]]
    assert actions[:2] == ["person_role_set", "person_role_set"]
    history = call("GET", "/api/v2/people/gary", who=ann)[1]["history"]
    assert history[0]["action"] == "person_role_set" and history[0]["role"] == "user"


def test_an_invited_or_removed_person_gets_no_role(api):
    call = api["call"]
    invite(api)
    assert call("PUT", "/api/v2/people/ann/role", {"role": "admin"})[0] == 409
    assert call("POST", "/api/v2/people/ann/password-reset", {})[0] == 409
    assert call("PUT", "/api/v2/people/nobody/role", {"role": "admin"})[0] == 404


def test_a_password_reset_link_ends_every_session_and_works_once(api, caplog):
    caplog.set_level(logging.DEBUG)
    call, world = api["call"], api["world"]
    ann = _accepted_ann(api)
    assert call("POST", "/api/v2/people/ann/password-reset", {}, who=api["member"])[0] == 403
    assert call("POST", "/api/v2/people/gary/password-reset", {})[0] == 409              # yourself: Settings
    assert call("GET", "/api/v2/me/people", who=ann)[0] == 200
    before = auth_db.get_user_by_id(ann["id"]).get("session_version") or 0
    code, out, _ = call("POST", "/api/v2/people/ann/password-reset", {"days": 3})
    assert code == 200 and len(out["token"]) >= 40 and out["expires_at"] - time.time() > 2.9 * 86400
    token = out["token"]
    assert call("GET", "/api/v2/me/people", who=ann, sv=before)[0] == 401               # signed out at once
    from gateway.auth.password import verify_password
    assert not verify_password(auth_db.get_user_by_username("ann")["password_hash"], "a long password")   # old one gone
    stored = auth_db.latest_password_reset(ann["id"])
    assert stored["token_hash"] == pp.hash_token(token) and token not in json.dumps(stored)
    assert _told(world, "ann") == ["Your password was reset by Gary"]
    assert call("GET", "/api/v2/people/ann")[1]["password_reset"]["expires_at"] == out["expires_at"]
    # The person's side.
    code, who, _ = call("POST", "/auth/reset/check", {"token": token}, who=None, csrf=False)
    assert code == 200 and who["username"] == "ann" and who["reset_by"] == "Gary" and who["min_password"] == 10
    assert call("POST", "/auth/reset/check", {"token": token + "x"}, who=None, csrf=False)[0] == 410
    assert call("POST", "/auth/reset/accept", {"token": token, "password": "short"}, who=None, csrf=False)[0] == 400
    code, done, cookies = call("POST", "/auth/reset/accept", {"token": token, "password": "a new long password"},
                               who=None, csrf=False)
    assert code == 200 and "access_token" in cookies
    assert verify_password(auth_db.get_user_by_username("ann")["password_hash"], "a new long password")
    assert call("POST", "/auth/reset/accept", {"token": token, "password": "another long one"},
                who=None, csrf=False)[0] == 410                                          # once
    # A newer link stops the older one.
    first = call("POST", "/api/v2/people/ann/password-reset", {})[1]["token"]
    second = call("POST", "/api/v2/people/ann/password-reset", {})[1]["token"]
    assert call("POST", "/auth/reset/check", {"token": first}, who=None, csrf=False)[0] == 410
    assert call("POST", "/auth/reset/check", {"token": second}, who=None, csrf=False)[0] == 200
    logged = caplog.text + json.dumps(auth_db.list_audit(limit=50))
    assert token not in logged and "a new long password" not in logged
    actions = [a["action"] for a in call("GET", "/api/v2/people/audit")[1]["actions"]]
    assert actions[:3] == ["password_reset_link", "password_reset_link", "password_reset_done"]


def test_the_reset_page_keeps_the_secret_out_of_addresses(api):
    code, html, _ = api["call"]("GET", "/reset", who=None, csrf=False)
    assert code == 200 and "history.replaceState" in html and "location.hash" in html
    assert "/auth/reset/accept" in html and "no-referrer" in html


def test_a_household_admin_is_made_from_the_persons_page(api):
    call = api["call"]
    _accepted_ann(api)                                       # she joins the household agent's household
    assert call("PUT", "/api/v2/people/ann/household-admin", {"on": "yes"})[0] == 400
    assert call("PUT", "/api/v2/people/ann/household-admin", {"on": True}, who=api["member"])[0] == 403
    code, out, _ = call("PUT", "/api/v2/people/ann/household-admin", {"on": True})
    assert code == 200 and out["household"]["admins"] == ["ann"]
    page = call("GET", "/api/v2/people/ann")[1]
    assert page["household"]["id"] == "household" and page["household_admin"] and page["can"]["household_admin"]
    assert _told(api["world"], "ann") == ["Gary made you the household admin of Household"]
    assert call("PUT", "/api/v2/people/ann/household-admin", {"on": False})[1]["household"]["admins"] == []


def test_deleting_a_calendar_for_good_also_drops_its_read_only_key(tmp_path, monkeypatch):
    class Rt:
        env = {"XDG_CONFIG_HOME": str(tmp_path)}
    host = ch.CalendarHost(Rt())
    monkeypatch.setattr(host, "_setup", lambda add=None, **extra: [])
    path = ch.readers_file(Rt.env)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"ann": "a", "gary": "g"}))
    host.purge_person("ann")
    assert json.loads(path.read_text()) == {"gary": "g"} and path.stat().st_mode & 0o777 == 0o600


def test_admin_actions_say_who_what_and_to_whom(api):
    """People › Admin actions (4 Dec, a table): each row names who it was about from the account (not an email), and
    what it changed in plain words; an old "setup_wipe" row stays readable; nothing secret is sent."""
    assert invite(api)[0] == 201
    gary, ann = auth_db.get_user_by_username("gary"), auth_db.get_user_by_username("ann")
    auth_db.write_audit_log(gary["id"], "admin_set_password", target_type="user", target_id=ann["id"],
                            metadata={"email": "ann@example.org"})
    auth_db.write_audit_log(gary["id"], "update_user", target_type="user", target_id=ann["id"], metadata={"role": "admin"})
    auth_db.write_audit_log(None, "setup_wipe", metadata={"agents": 3, "users": 0})
    auth_db.write_audit_log(gary["id"], "person_role_set", target_type="user", target_id=ann["id"],
                            metadata={"username": "ann", "role": "user", "was": "admin"})
    rows = api["call"]("GET", "/api/v2/people/audit")[1]["actions"]
    by = {r["action"]: r for r in rows}
    assert by["admin_set_password"]["about"] == "Ann" and by["admin_set_password"]["about_username"] == "ann"
    assert by["update_user"]["detail"] == {"role": "manages Logos"}
    invited = by["person_invited"]
    assert invited["by"] == "Gary" and invited["by_username"] == "gary" and invited["about"] == "Ann"
    assert invited["detail"]["set_up"] == ["chat", "calendar", "household agent", "reading email"] and invited["detail"]["until"] > 0
    assert by["setup_wipe"]["about"] == "" and by["setup_wipe"]["by"] == ""
    assert by["person_role_set"]["detail"] == {"role": "member"} and by["person_role_set"]["about"] == "Ann"
    assert "ann@example.org" not in str(rows)


def test_admin_history_is_read_a_page_at_a_time(api):
    """Admin actions: at most 100 to a request, ``total`` says how many there are, ``offset`` reaches the older ones."""
    gary = auth_db.get_user_by_username("gary")
    for i in range(130):
        auth_db.write_audit_log(gary["id"], "person_removed", metadata={"username": f"guest{i}"})
    status, body = api["call"]("GET", "/api/v2/people/audit")[:2]
    assert status == 200 and len(body["actions"]) == 100 and body["total"] >= 130 and body["offset"] == 0
    first = [a["about_username"] for a in body["actions"]]
    status, more = api["call"]("GET", "/api/v2/people/audit?offset=100&limit=500")[:2]
    assert status == 200 and 30 <= len(more["actions"]) <= 100 and more["offset"] == 100 and more["total"] == body["total"]
    assert not set(first) & {a["about_username"] for a in more["actions"]}
    status, small = api["call"]("GET", "/api/v2/people/audit?offset=3&limit=2")[:2]
    assert [a["about_username"] for a in small["actions"]] == first[3:5]
    assert api["call"]("GET", "/api/v2/people/audit?offset=x&limit=-4")[0] == 200


# ── your own chat account (12 Dec: the setup page's admin had none) ─────────────────────────────

def test_someone_without_a_chat_account_makes_one_with_their_logos_password(api, caplog):
    caplog.set_level(logging.DEBUG)
    from gateway.auth.password import hash_password
    call, mx = api["call"], api["world"]["mx"]
    bela = api["member"]
    auth_db.update_user(bela["id"], password_hash=hash_password("bela's long password"))
    code, out, _ = call("GET", "/api/v2/me/chat-account", who=bela)
    assert code == 200 and out == {"matrix_id": "@bela:home.test", "exists": False}
    assert call("POST", "/api/v2/me/chat-account", {"password": "bela's long password"}, who=bela, csrf=False)[0] == 403
    assert call("POST", "/api/v2/me/chat-account", {"password": "bela's long password"}, who=None)[0] == 401
    code, out, _ = call("POST", "/api/v2/me/chat-account", {"password": "not it"}, who=bela)
    assert code == 403 and out["error"] == "wrong_password" and "bela" not in mx.people
    code, out, _ = call("POST", "/api/v2/me/chat-account", {"password": "bela's long password"}, who=bela)
    assert code == 201 and out["matrix_id"] == "@bela:home.test"
    assert mx.people == {"bela": "bela's long password"}               # the same password, as an invitation gives
    assert call("GET", "/api/v2/me/chat-account", who=bela)[1]["exists"] is True
    code, out, _ = call("POST", "/api/v2/me/chat-account", {"password": "bela's long password"}, who=bela)
    assert code == 409 and out["error"] == "exists"                     # never a second one, never a changed password
    logged = caplog.text + json.dumps(auth_db.list_audit(limit=50))
    assert "bela's long password" not in logged and "chat_account_made" in logged


def test_a_chat_server_that_does_not_answer_makes_nothing(api, monkeypatch):
    from gateway.auth.password import hash_password
    call, mx = api["call"], api["world"]["mx"]
    bela = api["member"]
    auth_db.update_user(bela["id"], password_hash=hash_password("bela's long password"))

    def down(local):
        raise OSError("connection refused")
    monkeypatch.setattr(mx, "available", down)
    assert call("GET", "/api/v2/me/chat-account", who=bela)[1]["exists"] is None
    code, out, _ = call("POST", "/api/v2/me/chat-account", {"password": "bela's long password"}, who=bela)
    assert code == 503 and out["error"] == "chat_down" and not mx.people


def test_setup_makes_chat_accounts_when_the_chat_server_runs(world, monkeypatch):
    app = web.Application()
    app["people_factory"] = lambda: world["mgr"]
    mx = world["mx"]
    out = people_api.make_chat_accounts(app, [("sam", "Sam", "sam's long password"), ("gary", "Gary", "x")])
    assert out["sam"] == {"matrix_id": "@sam:home.test"} and mx.people["sam"] == "sam's long password"
    assert out["gary"]["why"] == "it was there already" and "gary" not in mx.people      # left as it was

    def refused(local, password, display_name=""):
        raise RuntimeError(f"{local!r} cannot be a person's chat name")
    monkeypatch.setattr(mx, "register_person", refused)
    assert "cannot be" in people_api.make_chat_accounts(app, [("bo_2", "Bo", "pw long enough")])["bo_2"]["why"]
    # No chat server set up (or not running yet): nothing made, never an error; Settings offers it later.
    assert "why" in people_api.make_chat_accounts(web.Application(), [("tom", "Tom", "pw")])["tom"]
