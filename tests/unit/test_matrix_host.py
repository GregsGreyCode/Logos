"""gateway/matrix_host.py: the private Matrix server and agent accounts."""
import importlib.util
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_matrix_host_test", REPO / "gateway" / "matrix_host.py")
mh = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mh
spec.loader.exec_module(mh)

SETTINGS = {"MATRIX_SERVER_NAME": "logos.example.ts.net", "MATRIX_REGISTRATION_TOKEN": "tok"}


def test_the_server_is_private():
    env = mh.server_env(SETTINGS)
    assert env["CONDUWUIT_ALLOW_FEDERATION"] == "false"
    assert env["CONDUWUIT_TRUSTED_SERVERS"] == "[]"
    assert env["CONDUWUIT_REGISTRATION_TOKEN"] == "tok"          # sign-up only with the token
    assert env["CONDUWUIT_URL_PREVIEW_DOMAIN_CONTAINS_ALLOWLIST"] == "[]"
    assert env["CONDUWUIT_WELL_KNOWN__CLIENT"] == "https://logos.example.ts.net"


class Runner:
    def __init__(self):
        self.posts = []

    def http(self, url, *, data=None, headers=None, timeout=10):
        body = json.loads(data) if data else None
        self.posts.append((url, body))
        if body and "auth" not in body:          # first step: the server asks for the token
            raise urllib.error.HTTPError(url, 401, "", {}, io.BytesIO(json.dumps(
                {"session": "s1", "flows": [{"stages": ["m.login.registration_token"]}]}).encode()))
        assert body["auth"] == {"type": "m.login.registration_token", "token": "tok", "session": "s1"}
        return json.dumps({"access_token": "at", "user_id": "@dev-agent:logos.example.ts.net",
                           "device_id": "DEV1"}).encode()


class Runtime:
    def __init__(self, tmp_path):
        f = tmp_path / "matrix.env"
        f.write_text("".join(f"{k}={v}\n" for k, v in SETTINGS.items()))
        self.env = {"LOGOS_MATRIX_ENV": str(f)}
        self.runner = Runner()


def test_an_agent_gets_its_own_account_once(tmp_path):
    host = mh.MatrixHost(Runtime(tmp_path))
    login = host.agent_login("dev", {})
    assert login["MATRIX_USER_ID"] == "@dev-agent:logos.example.ts.net"
    assert login["MATRIX_ACCESS_TOKEN"] == "at" and login["MATRIX_DEVICE_ID"] == "DEV1"
    assert len(login["MATRIX_PASSWORD"]) >= 32
    assert host.rt.runner.posts[0][1]["username"] == "dev-agent"
    again = host.agent_login("dev", login)             # stored: no new account
    assert again == login and len(host.rt.runner.posts) == 2


def test_missing_settings_say_where(tmp_path):
    rt = Runtime(tmp_path)
    Path(rt.env["LOGOS_MATRIX_ENV"]).write_text("MATRIX_SERVER_NAME=x\n")
    with pytest.raises(mh.MatrixError, match="MATRIX_REGISTRATION_TOKEN"):
        mh.MatrixHost(rt).settings()


def test_no_settings_file_says_the_file_is_missing(tmp_path):
    """12 Dec: with no matrix.env the setup log said "MATRIX_SERVER_NAME is not set"."""
    rt = Runtime(tmp_path)
    Path(rt.env["LOGOS_MATRIX_ENV"]).unlink()
    with pytest.raises(mh.MatrixError, match="is missing: chat is not set up yet"):
        mh.MatrixHost(rt).settings()


def test_the_sandbox_policy_lets_matrix_ids_through():
    # Secret-storage key ids (and other Matrix ids in paths) contain an encoded '/'; the
    # sandbox proxy drops those unless the rule allows them, which broke cross-signing.
    import yaml
    policy = yaml.safe_load((REPO / "infra/agent-image/policy.yaml").read_text())
    for e in policy["network_policies"]["matrix"]["endpoints"]:
        assert e.get("allow_encoded_slash") is True


def test_a_written_recovery_key_is_handed_back_on_start(monkeypatch):
    from gateway import agent_runtime as art
    host = type("Host", (), {"up": lambda s: False, "url": lambda s: "http://172.17.0.1:6167",
                             "agent_login": lambda s, n, cur: {"MATRIX_ACCESS_TOKEN": "at",
                                                               "MATRIX_USER_ID": "@dev-agent:x"},
                             "set_display_name": lambda s, uid, tok, name: renamed.append((uid, name)) or True})
    renamed = []
    fake = type("M", (), {"MatrixHost": lambda rt: host(), "MatrixError": mh.MatrixError,
                          "agent_display_name": staticmethod(mh.agent_display_name)})
    monkeypatch.setattr(art, "_sibling", lambda name: fake)

    class RT:
        MATRIX_EXPORTED = art.AgentRuntime.MATRIX_EXPORTED
        MATRIX_RECOVERY_FILE = art.AgentRuntime.MATRIX_RECOVERY_FILE

        def __init__(self, files):
            self.files = files

        def get(self, vol, rel):
            return self.files.get((vol, rel), "")

        def agent_accounts(self):
            return []

    agent = {"name": "dev", "matrix": {"enabled": True}}
    cur = {}
    art.AgentRuntime._matrix_env(RT({}), agent, cur, "logos-home-dev")
    assert "MATRIX_RECOVERY_KEY" not in cur                 # first start: bootstrap writes one
    assert cur["MATRIX_RECOVERY_KEY_OUTPUT_FILE"] == "/opt/data/matrix-recovery-key"
    assert cur["MATRIX_REQUIRE_MENTION"] == "true"              # rooms: only when @mentioned
    assert cur["MATRIX_SESSION_SCOPE"] == "room"                # one conversation per room, no thread per message
    assert renamed == [("@dev-agent:x", "dev \U0001F916")]        # named in Element on every up
    cur = {"MATRIX_RECOVERY_KEY": "stale"}
    art.AgentRuntime._matrix_env(RT({("logos-home-dev", "matrix-recovery-key"): "EsT abc\n"}),
                                 agent, cur, "logos-home-dev")
    assert cur["MATRIX_RECOVERY_KEY"] == "EsT abc"
    art.AgentRuntime._matrix_env(RT({}), {"name": "dev"}, cur, "logos-home-dev")
    assert "MATRIX_RECOVERY_KEY" not in cur                 # Matrix off: nothing exported
    assert "MATRIX_REQUIRE_MENTION" not in cur
    assert "MATRIX_SESSION_SCOPE" not in cur
    art.AgentRuntime._matrix_env(RT({}), {"name": "dev", "matrix": {"enabled": True, "require_mention": False}},
                                 cur, "logos-home-dev")
    assert cur["MATRIX_REQUIRE_MENTION"] == "false"
    art.AgentRuntime._matrix_env(RT({}), {"name": "household", "display_name": "Household agent", "speaker_name": "Home",
                                          "matrix": {"enabled": True, "display_name": "Home \U0001F916"}},
                                 cur, "logos-home-household")
    assert cur["LOGOS_MENTION_NAMES"] == "Household agent,Home"    # "@Home" typed by hand asks it (logos-reply-mention)
    art.AgentRuntime._matrix_env(RT({}), {"name": "dev"}, cur, "logos-home-dev")
    assert "LOGOS_MENTION_NAMES" not in cur


def test_the_client_url_can_differ_from_the_server_name():
    env = mh.server_env({**SETTINGS, "MATRIX_SERVER_NAME": "example.org",
                         "MATRIX_CLIENT_URL": "https://logos.example.ts.net"})
    assert env["CONDUWUIT_SERVER_NAME"] == "example.org"
    assert env["CONDUWUIT_WELL_KNOWN__CLIENT"] == "https://logos.example.ts.net"
    assert "CONDUWUIT_WELL_KNOWN__SERVER" not in env          # no federation: nothing to announce


def test_the_first_user_token_is_read_from_the_server_log():
    log = ("\x1b[2m2026\x1b[0m INFO In order to use your new homeserver, you need to create its first "
           "user account.\nOpen your Matrix client of choice and register an account on example.org "
           "using the registration token \x1b[1mAbC123xyz\x1b[0m . Pick your own username.\n")
    assert mh.first_user_token(log) == "AbC123xyz"
    assert mh.first_user_token("nothing here") == ""


def test_no_name_suffix_and_no_announcements_call():
    env = mh.server_env(SETTINGS)
    assert env["CONDUWUIT_NEW_USER_DISPLAYNAME_SUFFIX"] == ""
    assert env["CONDUWUIT_ALLOW_ANNOUNCEMENTS_CHECK"] == "false"


def test_agent_display_name():
    assert mh.agent_display_name({"name": "gary", "display_name": "Gary's agent"}) == "Gary's agent \U0001F916"
    assert mh.agent_display_name({"name": "household", "display_name": "Household agent",
                                  "matrix": {"display_name": "Household \U0001F916"}}) == "Household \U0001F916"
    assert mh.agent_display_name({"name": "dev"}) == "dev \U0001F916"


# ── reset_password: a forgotten Matrix password ─────────────────────────────────────────────

class ResetServer:
    """A pretend Matrix server: the admin room answers the reset command, and records redactions."""
    def __init__(self, works=True):
        self.works, self.sent, self.redacted, self.logins, self.password = works, [], [], [], None

    def call(self, path, body=None, token="", method=""):
        if path.endswith("/login"):
            user = body["identifier"]["user"]
            self.logins.append(user)
            if user == "logos-admin":
                return {"access_token": "adm", "user_id": "@logos-admin:home"}
            return {"access_token": "u"} if self.works and body["password"] == self.password else {"errcode": "M_FORBIDDEN"}
        if "/directory/room/" in path:
            return {"room_id": "!admins:home"}
        if "/send/m.room.message/" in path:
            self.sent.append(body["body"])
            self.password = body["body"].split()[-1]
            return {"event_id": "$cmd"}
        if "/messages" in path:
            return {"chunk": [{"event_id": "$ans", "sender": "@conduit:home", "type": "m.room.message",
                               "content": {"body": "Successfully reset the password" if self.works else "No such user"}},
                              {"event_id": "$cmd", "sender": "@logos-admin:home", "type": "m.room.message"},
                              {"event_id": "$old", "sender": "@conduit:home", "type": "m.room.message",
                               "content": {"body": "an earlier answer"}}]}       # newest first
        if "/redact/" in path:
            self.redacted.append(path.split("/redact/")[1].split("/")[0])
            return {"event_id": "$r"}
        return {}


def reset_host(monkeypatch, server):
    from gateway import matrix_host as mh
    host = mh.MatrixHost.__new__(mh.MatrixHost)
    monkeypatch.setattr(host, "settings", lambda: {"MATRIX_SERVER_NAME": "home", "MATRIX_REGISTRATION_TOKEN": "t",
                                                    "MATRIX_ADMIN_PASSWORD": "admin-pw"}, raising=False)
    monkeypatch.setattr(host, "_call", server.call, raising=False)
    return host


def test_a_reset_gives_a_working_password_and_leaves_no_trace_in_the_admin_room(monkeypatch):
    server = ResetServer()
    host = reset_host(monkeypatch, server)
    password = host.reset_password("bela", sleep=lambda s: None)
    assert server.sent == [f"!admin users reset-password bela {password}"]       # no --logout: her phone stays in
    assert len(password) >= 16 and server.logins == ["logos-admin", "bela"]          # proven by signing in once
    assert server.redacted == ["%24cmd", "%24ans"]                                   # command and answer redacted


def test_a_failed_reset_says_so_and_bad_names_are_refused(monkeypatch):
    from gateway.matrix_host import MatrixError
    host = reset_host(monkeypatch, ResetServer(works=False))
    with pytest.raises(MatrixError, match="did not take: No such user"):
        host.reset_password("nobody", sleep=lambda s: None)
    for bad in ("", "Bela Smith", "logos-admin", "../x"):
        with pytest.raises(MatrixError):
            host.reset_password(bad, sleep=lambda s: None)


class FreshServer:
    """A server that answers before its first-user token is in its log (13 Dec, third clean install)."""

    def __init__(self, token_after: int = 3, running: bool = False, admin: bool = False):
        self.reads, self.token_after, self.slept = 0, token_after, 0
        self.is_running, self.admin, self.started = running, admin, 0

    def run(self, argv, *, input=None, text=True):
        out = ""
        if argv[:2] == ["docker", "logs"]:
            self.reads += 1
            out = "INFO using the registration token FirstTok . Pick" if self.reads >= self.token_after else "INFO starting"
        elif argv[:2] == ["docker", "ps"]:
            out = mh.CONTAINER if self.is_running else ""
        elif argv[:2] == ["docker", "run"]:
            self.started += 1
            self.is_running = True
        return type("P", (), {"returncode": 0, "stdout": out, "stderr": ""})()

    def http(self, url, *, data=None, headers=None, timeout=10, method=None):
        body = json.loads(data) if data else None
        if url.endswith("/login"):
            if self.admin:
                return json.dumps({"access_token": "adm"}).encode()
            raise urllib.error.HTTPError(url, 403, "", {}, io.BytesIO(b'{"errcode": "M_FORBIDDEN"}'))
        if url.endswith("/register"):
            if "auth" not in body:
                raise urllib.error.HTTPError(url, 401, "", {}, io.BytesIO(b'{"session": "s"}'))
            assert body["auth"]["token"] == "FirstTok" and body["username"] == mh.ADMIN
            self.admin = True
            return json.dumps({"access_token": "adm", "user_id": "@logos-admin:x"}).encode()
        return b"{}"

    def sleep(self, s):
        self.slept += s


class AdminRuntime(Runtime):
    def __init__(self, tmp_path, server):
        super().__init__(tmp_path)
        Path(self.env["LOGOS_MATRIX_ENV"]).write_text(
            "".join(f"{k}={v}\n" for k, v in {**SETTINGS, "MATRIX_ADMIN_PASSWORD": "pw"}.items()))
        self.runner = server

    def run(self, cmd, *, input=None, check=True):
        return self.runner.run(cmd).stdout


def _stamp(host):
    import hashlib
    env = mh.server_env(host.settings())
    return hashlib.sha256((json.dumps(env, sort_keys=True) + mh.IMAGE).encode()).hexdigest()[:16]


def test_a_fresh_server_waits_for_its_first_user_token(tmp_path, monkeypatch):
    """The token appears a moment after the server answers: read again, a second apart, then @logos-admin is made."""
    server = FreshServer(token_after=4)
    host = mh.MatrixHost(AdminRuntime(tmp_path, server))
    monkeypatch.setattr(host, "_label", lambda: "")
    monkeypatch.setattr(host, "bind_address", lambda: "172.17.0.1")
    assert host.up() is True
    assert server.admin and server.reads == 4 and server.slept == 3
    assert host.admin == "made"


def test_an_already_running_server_still_gets_its_admin(tmp_path, monkeypatch):
    """13 Dec: the second `up` found the server running with the same settings and returned without making the admin."""
    server = FreshServer(token_after=1, running=True)
    host = mh.MatrixHost(AdminRuntime(tmp_path, server))
    monkeypatch.setattr(host, "_label", lambda: _stamp(host))
    assert host.up() is False and server.started == 0
    assert server.admin
    server.reads = 0
    assert host.up() is False and server.reads == 0            # there now: signing in is all it takes
    assert host.admin == "there"


def test_no_token_ever_is_a_missing_admin_not_a_crash(tmp_path):
    server = FreshServer(token_after=99)
    host = mh.MatrixHost(AdminRuntime(tmp_path, server))
    with pytest.raises(mh.AdminMissing, match="no first-user token"):
        host.ensure_admin()
    assert server.reads == mh.FIRST_TOKEN_TRIES
    assert issubclass(mh.AdminMissing, mh.MatrixError)


def test_an_agent_starts_when_only_the_admin_is_missing(monkeypatch, capsys):
    from gateway import agent_runtime as art

    def up(s):
        raise mh.AdminMissing("no admin")
    host = type("Host", (), {"up": up, "url": lambda s: "http://172.17.0.1:6167",
                             "agent_login": lambda s, n, cur: {"MATRIX_ACCESS_TOKEN": "at", "MATRIX_USER_ID": "@dev-agent:x"},
                             "set_display_name": lambda s, uid, tok, name: False})
    fake = type("M", (), {"MatrixHost": lambda rt: host(), "MatrixError": mh.MatrixError, "AdminMissing": mh.AdminMissing,
                          "agent_display_name": staticmethod(mh.agent_display_name)})
    monkeypatch.setattr(art, "_sibling", lambda name: fake)
    rt = type("RT", (), {"MATRIX_EXPORTED": art.AgentRuntime.MATRIX_EXPORTED,
                         "MATRIX_RECOVERY_FILE": art.AgentRuntime.MATRIX_RECOVERY_FILE, "get": lambda s, v, r: "", "agent_accounts": lambda s: []})()
    cur = {}
    art.AgentRuntime._matrix_env(rt, {"name": "dev", "matrix": {"enabled": True}}, cur, "logos-home-dev")
    assert cur["MATRIX_ACCESS_TOKEN"] == "at"
    assert "no admin" in capsys.readouterr().err


def test_logos_matrix_up_says_whether_the_admin_was_made(monkeypatch, capsys):
    """12 Dec fresh install: `scripts/logos-matrix up` made the admin account without saying so. Name only, no password."""
    import importlib.machinery, importlib.util
    path = Path(__file__).resolve().parents[2] / "scripts" / "logos-matrix"
    loader = importlib.machinery.SourceFileLoader("logos_matrix_cli", str(path))
    spec = importlib.util.spec_from_loader("logos_matrix_cli", loader)
    cli = importlib.util.module_from_spec(spec)
    loader.exec_module(cli)
    for state, started, line in (("made", True, "Admin account made: @logos-admin"),
                                 ("there", False, "Admin account already there: @logos-admin")):
        class Host:
            def __init__(self, rt):
                self.admin = ""

            def up(self):
                self.admin = state
                return started
        monkeypatch.setattr("gateway.matrix_host.MatrixHost", Host)
        monkeypatch.setattr("gateway.agent_runtime.AgentRuntime", lambda repo: None)
        assert cli.up() == 0
        out = capsys.readouterr().out
        assert line in out and "pw" not in out


def test_an_agents_account_is_never_among_the_accounts_an_agent_answers(monkeypatch):
    """logos-group-follow: agents never start each other, so no agent's chat account is in another's allowed users."""
    from gateway import agent_runtime as art
    host = type("Host", (), {"up": lambda s: False, "url": lambda s: "http://172.17.0.1:6167",
                             "agent_login": lambda s, n, cur: {"MATRIX_ACCESS_TOKEN": "at", "MATRIX_USER_ID": "@juno-agent:x"},
                             "set_display_name": lambda s, uid, tok, name: True})
    fake = type("M", (), {"MatrixHost": lambda rt: host(), "MatrixError": mh.MatrixError,
                          "agent_display_name": staticmethod(mh.agent_display_name)})
    monkeypatch.setattr(art, "_sibling", lambda name: fake)

    class RT:
        MATRIX_EXPORTED = art.AgentRuntime.MATRIX_EXPORTED
        MATRIX_RECOVERY_FILE = art.AgentRuntime.MATRIX_RECOVERY_FILE

        def get(self, vol, rel):
            return ""

        def agent_accounts(self):
            return ["@sam-agent:x", "@juno-agent:x"]

    cur = {}
    agent = {"name": "juno", "matrix": {"enabled": True, "allowed_users": ["@gary:x", "@Sam-Agent:x", "@bela:x"]}}
    art.AgentRuntime._matrix_env(RT(), agent, cur, "logos-home-juno")
    assert cur["MATRIX_ALLOWED_USERS"] == "@gary:x,@bela:x"


def test_the_agents_list_is_every_agent_with_chat_on(tmp_path, monkeypatch):
    from gateway import agent_runtime as art
    (tmp_path / "agents").mkdir()
    for name, on in (("juno", True), ("sam", True), ("quiet", False)):
        (tmp_path / "agents" / f"{name}.yaml").write_text(f"name: {name}\nmatrix:\n  enabled: {str(on).lower()}\n")
    monkeypatch.setattr(art, "_sibling", lambda n: type("M", (), {"MatrixHost": lambda rt: type(
        "H", (), {"settings": lambda s: {"MATRIX_SERVER_NAME": "example.org"}})()}))
    rt = art.AgentRuntime(tmp_path, object(), env={"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / ".c")})
    assert rt.agent_accounts() == ["@juno-agent:example.org", "@sam-agent:example.org"]
    monkeypatch.setattr(art, "_sibling", lambda n: type("M", (), {"MatrixHost": lambda rt: type(
        "H", (), {"settings": lambda s: 1 / 0})()}))
    assert rt.agent_accounts() == []
