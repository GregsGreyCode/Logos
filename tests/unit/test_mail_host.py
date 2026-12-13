"""gateway/mail_host.py: the mail service's config comes from private files, never the command line."""
import json

import pytest

from gateway import mail_host as mh


class FakeRunner:
    def __init__(self):
        self.ran = []

    def run(self, argv, input=None, text=True):
        self.ran.append(argv)
        return type("C", (), {"returncode": 1})()

    def http(self, url, timeout=3):
        return b"{}"

    def sleep(self, s):
        pass


class FakeRuntime:
    def __init__(self, env, agents, home_env):
        self.env, self._agents, self.home_env = env, agents, home_env
        self.runner, self.calls, self.inputs = FakeRunner(), [], []

    def defined(self):
        return list(self._agents)

    def load(self, name):
        return self._agents[name]

    def get(self, volume, rel):
        return self.home_env.get(volume, "")

    def run(self, cmd, *, input=None, check=True):
        self.calls.append(cmd)
        self.inputs.append(input)
        return "172.17.0.1\n" if cmd[:3] == ["docker", "network", "inspect"] else ""


AGENTS = {"gary": {"mail": {"enabled": True, "person": "gary"}}, "bela": {"mail": {"enabled": True, "person": "bela"}},
          "household": {"role": "household"}}
HOMES = {"logos-home-gary": "LOGOS_MAIL_TOKEN=tg\n", "logos-home-bela": "LOGOS_MAIL_TOKEN=tb\n"}


def write_box(tmp_path, person, box):
    """A login file as it was before F43 (one per person): it is moved on the first read."""
    d = tmp_path / "logos" / "mail"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{person}.json").write_text(json.dumps(box))
    return {"XDG_CONFIG_HOME": str(tmp_path)}


def test_nothing_starts_until_a_mailbox_is_connected(tmp_path):
    rt = FakeRuntime({"XDG_CONFIG_HOME": str(tmp_path)}, AGENTS, HOMES)
    assert mh.MailHost(rt).up() is False
    assert [c for c in rt.calls if c[:2] != ["docker", "ps"]] == []          # only asks whether it is running


def test_the_last_mailbox_disconnected_stops_the_service(tmp_path, monkeypatch):
    rt = FakeRuntime({"XDG_CONFIG_HOME": str(tmp_path)}, AGENTS, HOMES)
    monkeypatch.setattr(mh.MailHost, "running", lambda self: True)
    assert mh.MailHost(rt).up() is False
    assert ["docker", "rm", "-f", mh.CONTAINER] in rt.calls


def test_up_passes_logins_on_stdin_and_locks_the_container_down(tmp_path):
    env = write_box(tmp_path, "gary", {"kind": "outlook", "address": "g@hotmail.example", "client_id": "cid",
                                       "refresh_token": "SECRET-R"})
    write_box(tmp_path, "bela", {"kind": "gmail", "address": "b@gmail.example"})          # no password: ignored
    rt = FakeRuntime(env, AGENTS, HOMES)
    assert mh.MailHost(rt).up() is True
    (config,) = [i for i in rt.inputs if i]
    cfg = json.loads(config)
    assert cfg["agents"] == {"bela": {"token": "tb", "person": "bela", "role": "person"},
                             "gary": {"token": "tg", "person": "gary", "role": "person"}}
    (bid,) = cfg["mailboxes"]
    box = cfg["mailboxes"][bid]
    assert mh.BOX_ID.match(bid) and box["person"] == "gary" and box["refresh_token"] == "SECRET-R"
    assert box["carried_over"] is True                                                  # migrated from gary.json
    (start,) = [c for c in rt.calls if c[:3] == ["docker", "run", "-d"]]
    for flag in ("--read-only", "--cap-drop", "ALL", "--user", "1000:1000", "--network", "logos-mail",
                 "172.17.0.1:8099:8099", "logos-mail:/data:ro", "logos-mail-state:/state"):
        assert flag in start
    assert not any("SECRET-R" in part for c in rt.calls for part in c)                  # never on a command line


def test_who_uses_mail():
    assert mh.uses_mail({"mail": {"enabled": True, "person": "gary"}})
    assert not mh.uses_mail({"mail": {"enabled": True}}) and not mh.uses_mail({"role": "household"})


def test_the_household_agent_never_reads_email_even_with_a_mail_block():
    home = {"role": "household", "mail": {"enabled": True, "person": "gary"}}
    assert not mh.uses_mail(home)
    with pytest.raises(ValueError, match="household agent never reads email"):
        mh.refuse_household("household", home)
    mh.refuse_household("household", {"role": "household"})                     # none: fine
    mh.refuse_household("gary", {"mail": {"enabled": True, "person": "gary"}})  # a person's agent: fine
    cfg = mh.service_config({"household": home, "gary": {"mail": {"enabled": True, "person": "gary"}}},
                            {"household": "th", "gary": "tg"}, {})
    assert list(cfg["agents"]) == ["gary"]                                       # no token for it


def test_the_permissions_table_lowers_drafts_for_the_service():
    """E3 step 1: a lowered "Save drafts" cell (gateway/permission_table.py) reaches the mail service as ``drafts``."""
    agents = {"alex": {"mail": {"enabled": True, "person": "alex"}}, "robin": {"mail": {"enabled": True, "person": "robin"}}}
    cfg = mh.service_config(agents, {"alex": "ta", "robin": "tr"}, {},
                            {"alex": {"email.draft": "suggest", "calendar.own_write": "none"}, "robin": {"email.draft": "tell"}})
    assert cfg["agents"]["alex"]["drafts"] == "suggest" and "drafts" not in cfg["agents"]["robin"]
    assert mh.drafts_state({"kind": "gmail", "drafts": True}) == "on"
    assert mh.drafts_state({"kind": "outlook", "drafts": True}) == "reconnect"
    assert mh.drafts_state({"kind": "outlook", "drafts": True, "scope": "Mail.ReadWrite"}) == "on"
    # 13 Dec: never touched (no ``drafts``) is on; only the person's own ``false`` is off.
    assert mh.drafts_state({"kind": "outlook", "scope": "Mail.ReadWrite"}) == "on"
    assert mh.drafts_state({"kind": "gmail"}) == "on" and mh.drafts_state({"kind": "outlook"}) == "reconnect"
    assert mh.drafts_state({"kind": "gmail", "drafts": False}) == "off"
    assert mh.drafts_state({"kind": "outlook", "drafts": False, "scope": "Mail.ReadWrite"}) == "off"


def test_up_gives_the_household_agent_no_mail_token(tmp_path):
    env = write_box(tmp_path, "gary", {"kind": "gmail", "address": "g@gmail.example", "app_password": "pw"})
    agents = {**AGENTS, "household": {"role": "household", "mail": {"enabled": True, "person": "gary"}}}
    rt = FakeRuntime(env, agents, {**HOMES, "logos-home-household": "LOGOS_MAIL_TOKEN=th\n"})
    assert mh.MailHost(rt).up() is True
    (config,) = [i for i in rt.inputs if i]
    assert "household" not in json.loads(config)["agents"] and '"th"' not in config


def test_one_file_per_mailbox_and_the_old_file_moves_once(tmp_path):
    env = write_box(tmp_path, "gary", {"kind": "outlook", "address": "g@hotmail.example", "client_id": "c",
                                       "refresh_token": "r", "exclude": ["bank.example"]})
    (old,) = mh.boxes_of(env, "gary")
    assert old["carried_over"] and old["exclude"] == ["bank.example"] and old["added"]
    assert not (tmp_path / "logos" / "mail" / "gary.json").exists()
    assert mh.migrate(env, "gary") is None                                   # nothing left to move
    new = mh.save_box(env, "gary", {"kind": "gmail", "address": "g@gmail.example", "app_password": "p" * 16})
    assert new["id"] != old["id"] and "carried_over" not in new
    assert [b["id"] for b in mh.boxes_of(env, "gary")] == [old["id"], new["id"]]          # oldest first
    boxes = mh.mailboxes(env, ["gary", "bela"])
    assert set(boxes) == {old["id"], new["id"]} and {b["person"] for b in boxes.values()} == {"gary"}
    assert mh.remove_box(env, "gary", old["id"]) and list(mh.mailboxes(env, ["gary"])) == [new["id"]]


def test_forget_token_takes_only_a_mailbox_id(tmp_path):
    rt = FakeRuntime({"XDG_CONFIG_HOME": str(tmp_path)}, AGENTS, HOMES)
    host = mh.MailHost(rt)
    host.forget_token("0a1b2c3d")
    assert "rm -f /s/outlook-0a1b2c3d.token" in rt.calls[-1][-1]
    for bad in ("gary", "../x", "0a1b2c3d; rm -rf /"):
        with pytest.raises(mh.MailError):
            host.forget_token(bad)


# ── E3 step 2: the person's own token for sending their drafts ──────────────────────────────────

def test_each_person_with_a_mailbox_gets_their_own_screen_token(tmp_path):
    env = write_box(tmp_path, "gary", {"kind": "outlook", "address": "g@hotmail.example", "client_id": "cid",
                                       "refresh_token": "R"})
    rt = FakeRuntime(env, AGENTS, HOMES)
    assert mh.MailHost(rt).up() is True
    cfg = json.loads([i for i in rt.inputs if i][0])
    token = mh.person_token(env, "gary")
    assert cfg["people"] == {"gary": token}                       # bela has no mailbox: no token for her
    assert len(token) == 64 and token != mh.person_token(env, "bela") and token == mh.person_token(env, "gary")
    assert token not in ("tg", "tb") and not any(token in part for c in rt.calls for part in c)   # never on a command line
    # service_config itself is unchanged (pinned elsewhere byte for byte): the people are added by up().
    assert "people" not in mh.service_config({"gary": AGENTS["gary"]}, {"gary": "tg"}, {})


def test_may_send_gmail_always_outlook_only_with_mail_send():
    assert mh.may_send({"kind": "gmail"})
    assert not mh.may_send({"kind": "outlook", "scope": "Mail.Read Mail.ReadWrite"})
    assert mh.may_send({"kind": "outlook", "scope": "https://graph.microsoft.com/Mail.Send offline_access"})
    assert not mh.may_send({"kind": "other", "scope": "Mail.Send"})
