"""F27 Homelab safety: gateway/homelab_gate.py, the logos-homelab plugin, and how `up` wires them.

Nothing here reaches a homelab: actions point at a stand-in HTTP server on 127.0.0.1, or the
runner is replaced by a recorder.
"""
import asyncio
import importlib.util
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import homelab_gate as hg
from tests.unit.test_agent_runtime import FakeRunner, repo, rt  # noqa: F401  (repo is a fixture)

REPO = Path(__file__).resolve().parents[2]
KEY = b"k" * 32
HOUSE = """\
name: house
display_name: Household agent
role: household
owners: [gary, bela]
image: logos-agent:0.23.1
soul: souls/general/soul.md
policy: infra/agent-image/policy.yaml
providers: []
matrix: {enabled: true}
homelab: {enabled: true, changes: true}
model: {provider: lmstudio, base_url: http://10.0.0.5:1234/v1, default: some/model, context_length: 65536}
"""
MENU = {
    "live": True,
    "approvers": ["gary"],
    "actions": {
        "jellyfin_health": {"label": "Is Jellyfin up?", "kind": "read", "url": "http://192.0.2.30:8096/health"},
        "restart_jellyfin": {"label": "Restart Jellyfin", "kind": "change", "method": "POST",
                             "url": "http://192.0.2.40:9000/hooks/restart", "secret": "hooks", "about": "Restarts the container"},
    },
}
ADMINS = ["gary", "alex"]


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}


def write_menu(env, menu=MENU, mode=0o600):
    d = hg.config_dir(env)
    d.mkdir(parents=True, exist_ok=True)
    p = d / hg.MENU_FILE
    p.write_text(json.dumps(menu))
    os.chmod(p, mode)
    return p


class Recorder:
    def __init__(self, ok=True, status=200, text="fine"):
        self.calls, self.ok, self.status, self.text = [], ok, status, text

    def __call__(self, action, env):
        self.calls.append(action["id"])
        return {"ok": self.ok, "status": self.status, "text": self.text}


HOUSE_DEF = yaml.safe_load(HOUSE)
READ_ONLY_DEF = {**HOUSE_DEF, "homelab": {"enabled": True}}


# ── who may ──────────────────────────────────────────────────────────────────────────────────

def test_only_the_household_agent_and_read_only_by_default():
    assert hg.uses_gate(HOUSE_DEF) and hg.may_change(HOUSE_DEF)
    assert hg.uses_gate(READ_ONLY_DEF) and not hg.may_change(READ_ONLY_DEF)
    assert not hg.uses_gate({**HOUSE_DEF, "role": None})                       # a person's own agent: never
    assert not hg.uses_gate({**HOUSE_DEF, "homelab": {"enabled": False, "changes": True}})
    assert not hg.may_change({**HOUSE_DEF, "homelab": {"enabled": False, "changes": True}})
    assert not hg.uses_gate({**HOUSE_DEF, "homelab": {"enabled": "yes"}})       # only a real true
    tracked = yaml.safe_load((REPO / "agents/household.yaml").read_text())
    assert not hg.uses_gate(tracked) and not hg.may_change({**tracked, "homelab": {"enabled": True}})


def test_token_is_its_own():
    assert hg.token_for("house", key=KEY) != hg.token_for("other", key=KEY)
    from gateway import agent_rename
    assert hg.token_for("house", key=KEY) != agent_rename.token_for("house", key=KEY)


# ── the menu ─────────────────────────────────────────────────────────────────────────────────

def test_no_file_is_an_empty_menu(env):
    m = hg.load_menu(env)
    assert m["actions"] == {} and m["live"] is False and m["problems"] == []


def test_a_menu_others_can_read_is_refused_whole(env):
    write_menu(env, mode=0o644)
    m = hg.load_menu(env)
    assert m["actions"] == {} and "chmod 600" in m["problems"][0]


def test_bad_actions_are_left_out_with_a_reason(env):
    write_menu(env, {"actions": {
        "ok_read": {"label": "Fine", "kind": "read", "url": "https://192.0.2.5/x"},
        "read_post": {"label": "x", "kind": "read", "method": "POST", "url": "http://192.0.2.5/"},
        "change_get": {"label": "x", "kind": "change", "method": "DELETE", "url": "http://192.0.2.5/"},
        "login_in_url": {"label": "x", "kind": "read", "url": "http://user:pw@192.0.2.5/"},
        "no_scheme": {"label": "x", "kind": "read", "url": "ftp://192.0.2.5/"},
        "Bad-Id": {"label": "x", "kind": "read", "url": "http://192.0.2.5/"},
        "extra": {"label": "x", "kind": "read", "url": "http://192.0.2.5/", "command": "rm -rf /"},
        "secret_path": {"label": "x", "kind": "read", "url": "http://192.0.2.5/", "secret": "../etc/passwd"},
        "read_body": {"label": "x", "kind": "read", "url": "http://192.0.2.5/", "body": {"a": 1}},
        "no_label": {"kind": "read", "url": "http://192.0.2.5/"},
    }})
    m = hg.load_menu(env)
    assert list(m["actions"]) == ["ok_read"] and m["live"] is False
    assert len(m["problems"]) == 9
    assert any("a read uses GET" in p for p in m["problems"])
    assert any("no login in the url" in p for p in m["problems"])


def test_the_agent_sees_ids_and_labels_never_addresses(env):
    write_menu(env)
    out = hg.menu_for(env, "house", READ_ONLY_DEF)
    text = json.dumps(out)
    assert "192.0.2" not in text and "hooks" not in text
    assert [a["id"] for a in out["actions"]] == ["jellyfin_health", "restart_jellyfin"]
    assert out["actions"][1]["note"].endswith("read only") and out["may_change"] is False
    assert hg.menu_for(env, "house", HOUSE_DEF)["may_change"] is True
    write_menu(env, {"actions": {}})
    assert hg.menu_for(env, "house", HOUSE_DEF)["tell"] == hg.NOT_SET_UP


def test_asked_in_practice_then_live_still_only_writes_it_down(env):
    # 7 Dec: the approver was shown "Practice mode: approving only writes it down"; the menu going live must not change that.
    write_menu(env, {**MENU, "live": False})
    r = Recorder()
    _, req, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    write_menu(env)
    status, body, line = hg.decide(env, req["id"], "approve", {"username": "gary", "role": "admin"}, runner=r)
    assert status == 200 and r.calls == [] and line["event"] == "approved_practice" and "ask again" in body["message"]


def test_a_run_that_raises_is_still_written_down(env):
    write_menu(env)
    _, req, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=Recorder())
    def boom(action, env):
        raise RuntimeError("no")
    status, body, line = hg.decide(env, req["id"], "approve", {"username": "gary", "role": "admin"}, runner=boom)
    assert status == 200 and body["ok"] is False and line["event"] == "failed"


def test_an_answer_that_is_not_http_does_not_raise(env, monkeypatch):
    import http.client
    class Opener:
        def open(self, *a, **k):
            raise http.client.BadStatusLine("SSH-2.0")
    monkeypatch.setattr(hg.urllib.request, "build_opener", lambda *a: Opener())
    out = hg.run_action({"url": "http://192.0.2.4/", "method": "GET"}, env)
    assert out == {"ok": False, "status": 0, "text": "It did not answer (BadStatusLine)."}


# ── reads ────────────────────────────────────────────────────────────────────────────────────

def test_practice_mode_calls_nothing(env):
    write_menu(env, {**MENU, "live": False})
    r = Recorder()
    out, req, line = hg.act(env, "house", HOUSE_DEF, "jellyfin_health", ADMINS, runner=r)
    assert r.calls == [] and req is None and out["reason"] == "practice" and line["event"] == "read_practice"
    out, req, line = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    assert req is not None and r.calls == []                                   # asked, not run
    status, body, line = hg.decide(env, req["id"], "approve", {"username": "gary", "role": "admin"}, runner=r)
    assert status == 200 and r.calls == [] and line["event"] == "approved_practice" and "nothing was called" in body["message"]


def test_a_read_runs_at_once_and_is_logged_without_its_text(env):
    write_menu(env)
    r = Recorder(text="Healthy, 12 users")
    out, req, line = hg.act(env, "house", READ_ONLY_DEF, "jellyfin_health", ADMINS, runner=r)
    assert r.calls == ["jellyfin_health"] and req is None and out["done"] and out["result"] == "Healthy, 12 users"
    assert line == {**line, "event": "read", "agent": "house", "action": "jellyfin_health", "status": 200}
    assert "Healthy" not in hg.store_path(env).read_text()
    assert oct(hg.store_path(env).stat().st_mode & 0o777) == "0o600"


def test_reads_are_limited_an_hour(env):
    write_menu(env)
    r = Recorder()
    now = 1_000_000.0
    for i in range(hg.READS_PER_HOUR):
        hg.act(env, "house", HOUSE_DEF, "jellyfin_health", ADMINS, now=now + i, runner=r)
    out, _, line = hg.act(env, "house", HOUSE_DEF, "jellyfin_health", ADMINS, now=now + 30, runner=r)
    assert out["reason"] == "rate_limited" and line["event"] == "refused_limit" and len(r.calls) == hg.READS_PER_HOUR


def test_unknown_actions_are_refused_and_logged(env):
    write_menu(env)
    r = Recorder()
    out, req, line = hg.act(env, "house", HOUSE_DEF, "rm -rf /", ADMINS, runner=r)
    assert out["reason"] == "unknown" and "jellyfin_health" in out["tell"] and r.calls == [] and line["event"] == "refused_unknown"


# ── changes ──────────────────────────────────────────────────────────────────────────────────

def test_a_read_only_agent_cannot_even_ask(env):
    write_menu(env)
    r = Recorder()
    out, req, line = hg.act(env, "house", READ_ONLY_DEF, "restart_jellyfin", ADMINS, runner=r)
    assert out["reason"] == "read_only" and req is None and r.calls == [] and line["event"] == "refused_read_only"
    assert hg.pending(env) == []


def test_a_change_is_asked_never_run_on_the_agents_word(env):
    write_menu(env)
    r = Recorder()
    out, req, line = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    assert out["asked"] and r.calls == [] and req["approvers"] == ["gary"] and line["event"] == "asked"
    assert "Nothing changes until they tap Approve" in out["tell"]
    again, req2, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    assert again["reason"] == "waiting" and req2 is None and len(hg.pending(env)) == 1


def test_approvers_must_be_admins_else_every_admin(env):
    assert hg.approvers_of({"approvers": ["gary", "mallory"]}, ADMINS) == ["gary"]
    assert hg.approvers_of({"approvers": ["mallory"]}, ADMINS) == ADMINS
    assert hg.approvers_of({"approvers": []}, []) == []
    write_menu(env, {**MENU, "approvers": []})
    out, req, line = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", [], runner=Recorder())
    assert out["reason"] == "no_approver" and req is None


def test_asks_are_limited(env):
    menu = {"live": True, "actions": {f"c{i}": {"label": f"Change {i}", "kind": "change", "url": "http://192.0.2.4/"}
                                      for i in range(8)}}
    write_menu(env, menu)
    now = 2_000_000.0
    outs = [hg.act(env, "house", HOUSE_DEF, f"c{i}", ADMINS, now=now + i, runner=Recorder())[0] for i in range(7)]
    assert [o.get("reason") for o in outs[:5]] == [None] * 5
    assert outs[5]["reason"] == "rate_limited" and "today" in outs[5]["tell"]
    # The next day the old questions are dropped (expired), and asking works again.
    later = now + hg.ASK_KEEP_S + 10
    assert hg.act(env, "house", HOUSE_DEF, "c7", ADMINS, now=later, runner=Recorder())[0]["asked"]
    events = [l["event"] for l in hg.load(env)["log"]]
    assert events.count("expired") == 5


def test_only_an_approver_who_is_an_admin_decides(env):
    write_menu(env)
    r = Recorder()
    _, req, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    for user in ({"username": "bela", "role": "user"}, {"username": "alex", "role": "admin"},
                 {"username": "gary", "role": "user"}):                        # gary, demoted
        status, body, line = hg.decide(env, req["id"], "approve", user, runner=r)
        assert status == 403 and line["event"] == "refused_not_approver"
    assert r.calls == [] and len(hg.pending(env)) == 1


def test_deny_runs_nothing_and_approve_runs_once(env):
    write_menu(env)
    r = Recorder(text="restarted")
    gary = {"username": "gary", "role": "admin"}
    _, req, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    status, body, line = hg.decide(env, req["id"], "deny", gary, runner=r)
    assert status == 200 and r.calls == [] and line["event"] == "denied" and line["by"] == "gary"
    _, req, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    status, body, line = hg.decide(env, req["id"], "approve", gary, runner=r)
    assert status == 200 and r.calls == ["restart_jellyfin"] and line["event"] == "done" and body["result"] == "restarted"
    status, _, _ = hg.decide(env, req["id"], "approve", gary, runner=r)                # answered already
    assert status == 404 and r.calls == ["restart_jellyfin"]
    states = [q["state"] for q in hg.menu_for(env, "house", HOUSE_DEF)["your_requests"]]
    assert states == ["denied", "done"]


def test_a_change_taken_off_the_menu_is_not_run(env):
    write_menu(env)
    r = Recorder()
    _, req, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    write_menu(env, {**MENU, "actions": {"jellyfin_health": MENU["actions"]["jellyfin_health"]}})
    status, body, line = hg.decide(env, req["id"], "approve", {"username": "gary", "role": "admin"}, runner=r)
    assert status == 409 and r.calls == [] and line["event"] == "failed"


def test_a_question_not_answered_in_a_day_cannot_be_approved(env):
    write_menu(env)
    r = Recorder()
    _, req, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, now=1000.0, runner=r)
    status, _, _ = hg.decide(env, req["id"], "approve", {"username": "gary", "role": "admin"},
                             now=1000.0 + hg.ASK_KEEP_S + 1, runner=r)
    assert status == 404 and r.calls == []


# ── what the approvers see ───────────────────────────────────────────────────────────────────

def test_notifications_only_for_approvers_and_without_results(env):
    write_menu(env)
    r = Recorder(text="SECRET-RESULT")
    _, req, _ = hg.act(env, "house", HOUSE_DEF, "restart_jellyfin", ADMINS, runner=r)
    vis = {"house": "Household agent"}
    now = req["ts"] + 1
    items = hg.notification_items(env, {"username": "gary", "role": "admin"}, vis, now, 0)
    assert [i["kind"] for i in items] == ["homelab"]
    assert items[0]["title"] == "Household agent wants to: Restart Jellyfin" and items[0]["rid"] == req["id"]
    assert "Restarts the container" in items[0]["text"]
    assert hg.notification_items(env, {"username": "alex", "role": "admin"}, vis, now, 0) == []   # not its approver
    assert hg.notification_items(env, {"username": "bela", "role": "user"}, vis, now, 0) == []
    hg.decide(env, req["id"], "approve", {"username": "gary", "role": "admin"}, runner=r)
    items = hg.notification_items(env, {"username": "gary", "role": "admin"}, vis, now + 5, 0)
    assert [i["kind"] for i in items] == ["homelab_done"] and items[0]["text"] == "Done · You"
    assert "SECRET-RESULT" not in json.dumps(items)
    assert [i["kind"] for i in hg.notification_items(env, {"username": "alex", "role": "admin"}, vis, now + 5, 0)] == ["homelab_done"]


def test_push_never_says_more_when_alerts_are_private():
    req = {"id": "r1", "label": "Restart Jellyfin"}
    assert "Jellyfin" not in json.dumps(hg.push_message(req, True))
    assert "Restart Jellyfin" in hg.push_message(req, False)["title"]


# ── running an action, against a stand-in ────────────────────────────────────────────────────

@pytest.fixture
def standin():
    seen = []

    class H(BaseHTTPRequestHandler):
        def _answer(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen.append((self.command, self.path, self.headers.get("Authorization"), self.rfile.read(n) if n else b""))
            if self.path == "/moved":
                self.send_response(302)
                self.send_header("Location", "http://192.0.2.99/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = f"ok, you sent {self.headers.get('Authorization')}".encode()
            self.send_response(500 if self.path == "/broken" else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = _answer

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", seen
    srv.shutdown()


def test_run_sends_the_secret_and_never_shows_it(env, standin):
    base, seen = standin
    d = hg.config_dir(env) / hg.SECRETS_DIR
    d.mkdir(parents=True)
    (d / "hooks").write_text("s3cr3t-value\n")
    os.chmod(d / "hooks", 0o600)
    a = hg.check_action("restart", {"label": "Restart", "kind": "change", "url": base + "/hook", "secret": "hooks",
                                    "body": {"service": "jellyfin"}})
    out = hg.run_action(a, env)
    assert out["ok"] and out["status"] == 200 and "s3cr3t" not in out["text"] and "[secret]" in out["text"]
    assert seen[0][:3] == ("POST", "/hook", "Bearer s3cr3t-value") and json.loads(seen[0][3]) == {"service": "jellyfin"}
    os.chmod(d / "hooks", 0o644)
    out = hg.run_action(a, env)
    assert not out["ok"] and "chmod 600" in out["text"] and len(seen) == 1     # not sent at all


def test_run_follows_no_redirect_and_reports_failures(env, standin):
    base, seen = standin
    moved = hg.run_action(hg.check_action("m", {"label": "m", "kind": "read", "url": base + "/moved"}), env)
    assert moved["status"] == 302 and not moved["ok"] and len(seen) == 1
    broken = hg.run_action(hg.check_action("b", {"label": "b", "kind": "read", "url": base + "/broken"}), env)
    assert broken["status"] == 500 and not broken["ok"]
    gone = hg.run_action(hg.check_action("g", {"label": "g", "kind": "read", "url": "http://127.0.0.1:9/"}), env)
    assert gone["status"] == 0 and "did not answer" in gone["text"]


# ── HTTP: the agent's door and the approver's ────────────────────────────────────────────────

@pytest.fixture
def http(repo, monkeypatch):
    (repo / "agents" / "house.yaml").write_text(HOUSE)
    (repo / "agents" / "mine.yaml").write_text(HOUSE.replace("name: house", "name: mine").replace("role: household\n", ""))
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config")}
    r = rt(repo, FakeRunner(), env=env)
    write_menu(env)
    from gateway import alert_text, voice_id
    monkeypatch.setattr(alert_text, "key", lambda env=None: KEY)
    monkeypatch.setattr(voice_id, "display_name", lambda u: u.capitalize())
    audits = []
    import gateway.auth.db as auth_db
    monkeypatch.setattr(auth_db, "write_audit_log", lambda *a, **k: audits.append((a, k)))
    monkeypatch.setattr(auth_db, "list_users", lambda **k: ([{"username": "gary"}], 1))
    roles = {"u1": "admin", "u2": "user"}
    monkeypatch.setattr(auth_db, "get_user_by_id", lambda uid: {"role": roles.get(uid)})
    from gateway import dashboard_api as d
    who = {"id": "u1", "username": "gary", "display_name": "Gary", "role": "admin"}
    monkeypatch.setattr(d, "_user", lambda request: dict(who))
    pushed = []

    async def alert(app, req):
        pushed.append(req["id"])
        return 1
    monkeypatch.setattr(hg, "alert", alert)
    runs = Recorder()
    monkeypatch.setattr(hg, "run_action", runs)
    monkeypatch.setattr(hg.act, "__defaults__", (None, runs))
    monkeypatch.setattr(hg.decide, "__defaults__", (None, runs, None))

    class Backend:
        runtime = r

    def make():
        app = web.Application()
        app["sandbox_backend"] = Backend()
        hg.register(app)
        return app
    return make, env, who, pushed, audits, runs


def run(make, *steps):
    async def go():
        out = []
        async with TestClient(TestServer(make())) as c:
            for method, path, body in steps:
                resp = await c.request(method, path, json=body, headers={"X-CSRF-Token": "t"}, cookies={"csrf_token": "t"})
                out.append((resp.status, await resp.json()))
        return out
    return asyncio.run(go())


def test_the_agents_door_wants_its_own_token_and_the_gate(http):
    make, env, who, pushed, audits, runs = http
    t = hg.token_for("house", key=KEY)
    res = run(make,
              ("POST", hg.PATH, {"agent": "house", "token": "wrong", "op": "menu"}),
              ("POST", hg.PATH, {"agent": "mine", "token": hg.token_for("mine", key=KEY), "op": "menu"}),   # not household
              ("POST", hg.PATH, {"agent": "ghost", "token": hg.token_for("ghost", key=KEY), "op": "menu"}),
              ("POST", hg.PATH, {"agent": "house", "token": t, "op": "delete_everything"}),
              ("POST", hg.PATH, {"agent": "house", "token": t, "op": "menu"}),
              ("POST", hg.PATH, {"agent": "house", "token": t, "op": "run", "action": "jellyfin_health"}),
              ("POST", hg.PATH, {"agent": "house", "token": t, "op": "run", "action": "restart_jellyfin"}))
    assert [s for s, _ in res] == [403, 403, 403, 400, 200, 200, 200]
    assert [a["id"] for a in res[4][1]["actions"]] == ["jellyfin_health", "restart_jellyfin"]
    assert res[5][1]["done"] and runs.calls == ["jellyfin_health"]
    assert res[6][1]["asked"] and len(pushed) == 1 and runs.calls == ["jellyfin_health"]
    assert [a[0][1] for a in audits] == ["homelab_read", "homelab_asked"]
    assert all(a[0][0] is None and "fine" not in json.dumps(a[1]) for a in audits)


def test_the_approvers_door(http):
    make, env, who, pushed, audits, runs = http
    t = hg.token_for("house", key=KEY)
    run(make, ("POST", hg.PATH, {"agent": "house", "token": t, "op": "run", "action": "restart_jellyfin"}))
    rid = hg.pending(env)[0]["id"]
    who.update(id="u2", username="gary", role="admin")       # the login token says admin; the database does not
    (s, _), = run(make, ("POST", f"/api/v2/homelab/{rid}/approve", None))
    assert s == 403 and runs.calls == []
    who.update(id="u1")
    (s, _), = run(make, ("POST", f"/api/v2/homelab/{rid}/launch", None))
    assert s == 404
    (s, out), = run(make, ("POST", f"/api/v2/homelab/{rid}/approve", None))
    assert s == 200 and out["ok"] and runs.calls == ["restart_jellyfin"]
    assert audits[-1][0][:2] == ("u1", "homelab_done") and audits[-1][1]["metadata"]["by"] == "gary"


def test_only_the_agents_door_needs_no_login():
    from gateway.auth import middleware
    assert hg.PATH in middleware._PUBLIC_PATHS
    assert not any(p.startswith("/api/v2/homelab/") and p != hg.PATH for p in middleware._PUBLIC_PATHS)


# ── how `up` wires it ────────────────────────────────────────────────────────────────────────

def _house_rt(repo, monkeypatch, definition=HOUSE):
    (repo / "agents" / "house.yaml").write_text(definition)
    (repo / "infra/agent-image").mkdir(parents=True, exist_ok=True)
    (repo / "infra/agent-image/policy.yaml").write_text((REPO / "infra/agent-image/policy.yaml").read_text())
    (repo / "souls/_shared/homelab.md").write_text((REPO / "souls/_shared/homelab.md").read_text())
    from gateway import alert_text
    monkeypatch.setattr(alert_text, "key", lambda env=None: KEY)
    return rt(repo)


def test_policy_lets_through_the_one_path_and_only_when_enabled(repo, monkeypatch):
    r = _house_rt(repo, monkeypatch)
    rule = yaml.safe_load(r.policy_path("house", r.load("house")).read_text())["network_policies"]["homelab_gate"]["endpoints"][0]
    assert rule["host"] == "172.17.0.1" and rule["port"] == 8091 and "access" not in rule
    assert rule["rules"] == [{"allow": {"method": "POST", "path": hg.PATH}}]
    r = _house_rt(repo, monkeypatch, HOUSE.replace("enabled: true, changes: true", "enabled: false"))
    assert "homelab_gate" not in yaml.safe_load(r.policy_path("house", r.load("house")).read_text())["network_policies"]


def test_env_and_soul(repo, monkeypatch):
    r = _house_rt(repo, monkeypatch)
    monkeypatch.setattr(r, "_matrix_env", lambda agent, cur, home="": None)
    cur = dict(l.split("=", 1) for l in r.env_file(r.load("house"), "logos-home-house").splitlines() if "=" in l)
    from gateway import agent_runtime as art
    assert cur[hg.TOKEN_ENV] == hg.token_for("house", key=art._sibling("alert_text").key(r.env))
    assert cur[hg.URL_ENV] == "http://172.17.0.1:8091" + hg.PATH
    assert "through the gate only" in r.soul_text(r.load("house"))
    r = _house_rt(repo, monkeypatch, HOUSE.replace("role: household\n", ""))
    monkeypatch.setattr(r, "_matrix_env", lambda agent, cur, home="": None)
    cur = dict(l.split("=", 1) for l in r.env_file(r.load("house"), "logos-home-house").splitlines() if "=" in l)
    assert hg.TOKEN_ENV not in cur and "through the gate only" not in r.soul_text(r.load("house"))


def test_boundary_holds_the_gate():
    b = yaml.safe_load((REPO / "infra/agent-image/boundary.yaml").read_text())["network_policies"]["homelab_gate"]
    assert b["endpoints"][0]["rules"] == [{"allow": {"method": "POST", "path": hg.PATH}}]


# ── the plugin ───────────────────────────────────────────────────────────────────────────────

def plugin():
    spec = importlib.util.spec_from_file_location("logos_homelab_plugin", REPO / "infra/agent-plugins/logos-homelab/__init__.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_plugin_sends_only_the_id(monkeypatch, tmp_path):
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body = json.dumps({"asked": True, "tell": "Asked."}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    p = plugin()
    monkeypatch.setattr(p, "HOME", str(tmp_path))
    for k in (p.TOKEN_ENV, p.URL_ENV, p.AGENT_ENV):
        monkeypatch.delenv(k, raising=False)
    assert not p.available() and json.loads(p.run({"action": "x"}))["done"] is False
    (tmp_path / ".env").write_text(f"{p.TOKEN_ENV}=tok\n{p.URL_ENV}=http://127.0.0.1:{srv.server_port}{hg.PATH}\n{p.AGENT_ENV}=house\n")
    assert p.available()
    assert json.loads(p.run({"action": " restart_jellyfin ", "url": "http://evil"}))["asked"]
    p.list_actions({})
    srv.shutdown()
    assert seen == [{"agent": "house", "token": "tok", "op": "run", "action": "restart_jellyfin"},
                    {"agent": "house", "token": "tok", "op": "menu"}]
    tools = []
    p.register(type("Ctx", (), {"register_tool": lambda self, **k: tools.append(k)})())
    assert [t["name"] for t in tools][:2] == ["homelab_actions", "homelab_run"]      # then the connectors (test_home_connectors.py)
    assert "ONLY when a person in this chat asked" in tools[1]["schema"]["description"]


from tests.unit.test_boundary import _copy, _rt, needs_prover  # noqa: E402


@needs_prover
def test_the_household_agent_with_the_gate_on_is_within_the_boundary(tmp_path):
    repo = _copy(tmp_path)
    p = repo / "agents" / "household.yaml"
    p.write_text(p.read_text().replace("  enabled: false                # (docs/homelab-safety.md)",
                                       "  enabled: true                 # (docs/homelab-safety.md)"))
    r = _rt(repo, tmp_path)
    agent = r.load("household")
    assert hg.uses_gate(agent)
    assert "homelab_gate" in yaml.safe_load(r.policy_path("household", agent).read_text())["network_policies"]
    assert r.prove("household", agent) == "within_boundary"
