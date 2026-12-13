"""Settings › Backups (gateway/backups.py): one status of the nightly backup, one rule for ok, late, failed and never,
used by the page, the Backups widget and the doctor's Health row."""
import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import backups as b
from gateway import widgets as w

NOW = 1_800_000_000.0
H = 3600


def test_the_one_rule():
    assert b.rule(None, NOW) == b.NEVER
    assert b.rule(NOW - 3 * H, NOW) == b.OK
    assert b.rule(NOW - 26 * H, NOW) == b.OK
    assert b.rule(NOW - 27 * H, NOW) == b.LATE
    assert b.rule(NOW - 50 * H, NOW) == b.LATE
    assert b.rule(NOW - 51 * H, NOW) == b.FAILED
    assert b.rule(NOW - 3 * H, NOW, last_run_failed=True) == b.FAILED


def systemd(result="success", active="inactive", loaded="loaded", ended=None, next_us=None):
    def run(argv):
        if "show" in argv:
            return (f"LoadState={loaded}\nActiveState={active}\nResult={result}\nExecMainStartTimestamp=\n"
                    f"ExecMainExitTimestamp={'@%d' % ended if ended else ''}\n")
        return json.dumps([{"next": next_us, "unit": b.TIMER}] if next_us else [])
    return run


def backup_folder(tmp_path, last_ok=None, agents=("alex", "household")):
    base = tmp_path / "share"
    (base / "latest").mkdir(parents=True)
    if last_ok:
        (base / b.PROM).write_text("# HELP x\nlogos_backup_export_last_success_timestamp_seconds "
                                   f"{int(last_ok)}\nlogos_backup_export_bytes 3000000\n")
        (base / "latest" / "manifest.json").write_text(json.dumps({
            "finished": "2027-01-15T08:00:00Z", "agents": list(agents),
            "files": {"brain-alex.bundle": {"bytes": 1_000_000, "sha256": "x"}, "auth.db.gz": {"bytes": 2_000_000, "sha256": "y"}}}))
    return {"LOGOS_BACKUP_DIR": str(base)}


def test_status_from_the_files_and_systemd(tmp_path):
    env = backup_folder(tmp_path, last_ok=NOW - 3 * H)
    s = b.status(NOW, env, systemd(next_us=int((NOW + 5 * H) * 1e6)))
    assert s["state"] == b.OK and s["installed"] and not s["running"]
    assert s["last_ok"] == NOW - 3 * H and s["age_h"] == 3.0 and s["next_run"] == NOW + 5 * H
    assert s["agents"] == ["alex", "household"] and s["files"] == 3 and s["bytes"] == 3_000_000
    assert s["folder"] == env["LOGOS_BACKUP_DIR"] and s["last_failed"] is None


def test_a_reboot_does_not_forget_the_last_backup(tmp_path):
    """After a restart systemd has no record of the run (no timestamps, Result=success): the .prom file still says when."""
    env = backup_folder(tmp_path, last_ok=NOW - 10 * H)
    s = b.status(NOW, env, systemd())
    assert s["state"] == b.OK and s["last_ok"] == NOW - 10 * H
    assert b.widget_row(s) == {"name": "Logos export", "kind": "logos", "ran": NOW - 10 * H, "ok": True, "detail": ""}


def test_a_failed_run_after_the_last_success_is_failed(tmp_path):
    env = backup_folder(tmp_path, last_ok=NOW - 25 * H)
    s = b.status(NOW, env, systemd(result="exit-code", ended=int(NOW - H)))
    assert s["state"] == b.FAILED and s["last_failed"] == int(NOW - H)
    assert b.widget_row(s)["detail"] == "failed" and b.widget_row(s)["ran"] == int(NOW - H)
    # A failure older than the last success no longer counts
    s = b.status(NOW, env, systemd(result="exit-code", ended=int(NOW - 30 * H)))
    assert s["state"] == b.OK


def test_late_never_and_not_set_up(tmp_path):
    env = backup_folder(tmp_path, last_ok=NOW - 30 * H)
    assert b.widget_row(b.status(NOW, env, systemd()))["detail"] == "late"
    empty = {"LOGOS_BACKUP_DIR": str(tmp_path / "nothing")}
    s = b.status(NOW, empty, systemd())
    assert s["state"] == b.NEVER and s["installed"] and b.widget_row(s)["detail"] == "never ran"
    s = b.status(NOW, empty, systemd(loaded="not-found"))
    assert s["state"] == b.NEVER and not s["installed"] and b.widget_row(s) is None
    assert b.status(NOW, empty, systemd(active="activating"))["running"]


def test_the_folder_defaults_to_backup_export_at_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert b.folder({}) == tmp_path / "backup-export"
    assert str(b.folder({"LOGOS_BACKUP_DIR": "/mnt/x"})) == "/mnt/x"


def test_the_widget_alert_opens_the_backups_page(tmp_path):
    ws = w.Widgets(tmp_path / "widgets.json")
    ws.cache = {"backups": {"at": 5, "data": {"state": "needs", "summary": "Logos export: late",
                                             "items": [{"name": "Logos export", "ok": False}]}},
                "services": {"at": 6, "data": {"state": "needs", "summary": "1 down", "items": [{"name": "NAS", "up": False}]}}}
    links = {i["id"]: i["link"] for i in ws.needs(is_admin=True)}
    assert links == {"widget-backups": "#/settings/backups", "widget-services": "#/home"}


# ── GET /api/v2/backups ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def app(tmp_path, monkeypatch):
    role = {"role": "admin"}
    monkeypatch.setattr("gateway.dashboard_api._user", lambda request: {"role": role["role"], "username": "x", "id": "1"})
    monkeypatch.setattr(b, "status", lambda: {"state": "ok", "last_ok": NOW, "agents": ["alex"]})
    a = web.Application()
    b.register(a)
    a["role"] = role
    return a


def get(app, *roles):
    """One answer per role, in one server (an aiohttp app runs in one loop)."""
    async def run():
        out = []
        async with TestClient(TestServer(app)) as c:
            for role in roles or ("admin",):
                app["role"]["role"] = role
                r = await c.get("/api/v2/backups")
                out.append((r.status, await r.json()))
        return out
    got = asyncio.run(run())
    return got if len(got) > 1 else got[0]


def test_the_api_is_for_whoever_manages_logos(app):
    (code, body), (code2, body2) = get(app, "user", "admin")
    assert code == 403 and body["error"] == "forbidden"
    code, body = code2, body2
    assert code == 200 and body["state"] == "ok" and body["agents"] == ["alex"] and body["machines"] == []


def test_machine_backups_come_from_the_widget_when_servers_is_set_up(app, monkeypatch):
    class FakeWidgets:
        def conf(self, kid):
            return {"url": "https://pve:8006"} if kid == "servers" else None

        async def get(self, kind):
            return {"items": [{"name": "Logos export", "kind": "logos", "ok": True},
                              {"name": "Proxmox · pve", "kind": "machine", "ran": NOW, "ok": False, "detail": "failed", "extra": 1}]}
    app["widgets"] = FakeWidgets()
    code, body = get(app)
    assert body["machines"] == [{"name": "Proxmox · pve", "ran": NOW, "ok": False, "detail": "failed"}]


# ── Back up now ──────────────────────────────────────────────────────────────────────────────

def test_start_asks_systemd_for_the_service_without_waiting():
    seen = []
    assert b.start(lambda argv: seen.append(argv) or 0) is None
    assert seen == [["systemctl", "--user", "start", "--no-block", b.SERVICE]]
    assert b.start(lambda argv: 1) == "The backup could not start."


def test_what_back_up_now_adds():
    base = {"state": "ok", "running": False, "last_ok": NOW - 20 * H, "last_failed": None}
    assert b.with_asked(base, None, NOW)["wait_s"] == 0 and "asked" not in b.with_asked(base, None, NOW)
    s = b.with_asked(base, NOW - 5, NOW)                     # just pressed: running, though systemd may not say so yet
    assert s["running"] and s["asked"]["result"] == "running" and s["wait_s"] == b.MIN_GAP_S - 5
    s = b.with_asked({**base, "last_ok": NOW - 60}, NOW - 200, NOW)
    assert not s["running"] and s["asked"]["result"] == "done" and s["wait_s"] == b.MIN_GAP_S - 200
    s = b.with_asked({**base, "state": "failed", "last_failed": NOW - 60}, NOW - 200, NOW)
    assert s["asked"]["result"] == "failed"
    assert b.with_asked(base, NOW - b.MIN_GAP_S - 1, NOW)["wait_s"] == 0


@pytest.fixture
def run_app(tmp_path, monkeypatch):
    role = {"role": "admin"}
    monkeypatch.setattr("gateway.dashboard_api._user", lambda request: {"role": role["role"], "username": "x", "id": "1"})
    unit = {"running": False, "started": []}
    monkeypatch.setattr(b, "status", lambda: {"state": "ok", "running": unit["running"],
                                         "last_ok": __import__("time").time() - 20 * H, "last_failed": None})
    monkeypatch.setattr(b, "start", lambda: unit["started"].append(1))
    a = web.Application()
    b.register(a)
    a["role"], a["unit"] = role, unit
    return a


def post(app, steps):
    """(role, csrf header?) per step, in one server: [(status, body)]."""
    async def run():
        out = []
        async with TestClient(TestServer(app)) as c:
            for role, csrf in steps:
                app["role"]["role"] = role
                c.session.cookie_jar.update_cookies({"csrf_token": "t"})
                r = await c.post("/api/v2/backups/run", headers={"X-CSRF-Token": "t"} if csrf else {})
                out.append((r.status, await r.json(content_type=None) if r.content_type == "application/json" else None))
        return out
    return asyncio.run(run())


def test_back_up_now_needs_csrf_an_admin_and_waits_ten_minutes(run_app):
    got = post(run_app, [("admin", False), ("user", True), ("admin", True), ("admin", True)])
    assert got[0][0] == 403 and got[1][0] == 403                         # no CSRF token; not an admin
    assert got[2][0] == 202 and got[2][1]["running"]
    assert got[3][0] == 409                                               # just started: running already
    assert run_app["unit"]["started"] == [1]


def test_back_up_now_again_within_ten_minutes_is_refused(run_app, monkeypatch):
    run_app[b.ASKED] = __import__("time").time() - b.STARTING_S - 10      # started 40 s ago, and it has ended
    monkeypatch.setattr(b, "status", lambda: {"state": "ok", "running": False, "last_ok": __import__("time").time() - 5, "last_failed": None})
    (code, body), = post(run_app, [("admin", True)])
    assert code == 429 and body["error"] == "too_soon" and 0 < body["wait_s"] <= b.MIN_GAP_S
    assert run_app["unit"]["started"] == []


def test_back_up_now_while_the_nightly_one_runs_is_refused(run_app):
    run_app["unit"]["running"] = True
    (code, body), = post(run_app, [("admin", True)])
    assert code == 409 and body["error"] == "running" and run_app["unit"]["started"] == []
