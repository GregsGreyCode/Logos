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


# ── where the folder is (13 Dec) ─────────────────────────────────────────────────────────────

import os
import threading
from pathlib import Path
from types import SimpleNamespace


def mi(*rows):
    """mountinfo lines from (major:minor, place, fstype, source)."""
    return "\n".join(f"{i} 1 {dev} / {point} rw,relatime shared:{i} - {fs} {src} rw"
                     for i, (dev, point, fs, src) in enumerate(rows, start=20)) + "\n"


def fake_stat(devs, rdevs=None):
    """stat from {place: device}: a path has the device of the longest place it is under; rdevs: block nodes."""
    rdevs = rdevs or {}

    def stat(path):
        path = str(path)
        if path in rdevs:
            return SimpleNamespace(st_dev=os.makedev(0, 5), st_rdev=rdevs[path])
        if "missing" in path:
            raise FileNotFoundError(path)
        best = max((p for p in devs if path == p or path.startswith(p.rstrip("/") + "/")), key=len)
        return SimpleNamespace(st_dev=devs[best], st_rdev=0)
    return stat


def sysfs(tmp_path, disks):
    """/sys/dev/block links: {"8:1": "sda/sda1"} (a partition of sda), {"253:0": ("dm-0", ["sdb1"])} (LVM over sdb1)."""
    root = tmp_path / "sys"
    devices = root / "devices" / "block"
    (root / "dev" / "block").mkdir(parents=True)
    for majmin, spec in disks.items():
        if isinstance(spec, tuple):
            name, under = spec
            node = devices / name
            (node / "slaves").mkdir(parents=True)
            for u in under:
                (node / "slaves" / u).symlink_to(devices / ("sdb" if u.startswith("sdb") else "sda") / u)
        else:
            node = devices / spec
            node.mkdir(parents=True, exist_ok=True)
            if "/" in spec:
                (node / "partition").write_text("1\n")
        (root / "dev" / "block" / majmin).symlink_to(node)
    return root


DATA = Path("/home/u/.logos")


def test_where_a_network_share_even_behind_an_automount(tmp_path):
    root = mi(("8:1", "/", "ext4", "/dev/sda1"))
    stat = fake_stat({"/": os.makedev(8, 1), "/mnt/share": os.makedev(0, 177)})
    # An autofs trigger with the share mounted on top of it (as on a server with systemd automount): the share.
    text = root + mi(("0:34", "/mnt/share", "autofs", "systemd-1"), ("0:177", "/mnt/share", "nfs4", "nas:/export"))
    assert b.classify(Path("/mnt/share"), DATA, text, stat) == b.NETWORK
    assert b.classify(Path("/mnt/share/sub/dir"), DATA, text, stat) == b.NETWORK
    for fs in ("nfs", "cifs", "smb3", "fuse.sshfs", "9p"):
        assert b.classify(Path("/mnt/share"), DATA, root + mi(("0:177", "/mnt/share", fs, "x")), stat) == b.NETWORK, fs
    # The automount not mounted after all (the share is down): can't tell.
    stat2 = fake_stat({"/": os.makedev(8, 1), "/mnt/share": os.makedev(0, 34)})
    assert b.classify(Path("/mnt/share"), DATA, root + mi(("0:34", "/mnt/share", "autofs", "systemd-1")), stat2) == b.UNKNOWN


def test_where_the_same_disk(tmp_path):
    text = mi(("8:1", "/", "ext4", "/dev/sda1"))
    stat = fake_stat({"/": os.makedev(8, 1)})
    assert b.classify(Path("/home/u/backup-export"), DATA, text, stat) == b.SAME_DISK
    # A folder not made yet: where it would be.
    assert b.classify(Path("/home/u/missing/backup"), DATA, text, stat) == b.SAME_DISK
    # Another partition of the same disk is still the same disk.
    sys_root = sysfs(tmp_path, {"8:1": "sda/sda1", "8:2": "sda/sda2"})
    text2 = text + mi(("8:2", "/srv", "ext4", "/dev/sda2"))
    stat2 = fake_stat({"/": os.makedev(8, 1), "/srv": os.makedev(8, 2)})
    assert b.classify(Path("/srv/backup"), DATA, text2, stat2, sys_root) == b.SAME_DISK


def test_where_another_disk(tmp_path):
    sys_root = sysfs(tmp_path, {"8:1": "sda/sda1", "8:17": "sdb/sdb1", "253:0": ("dm-0", ["sdb1"])})
    text = mi(("8:1", "/", "ext4", "/dev/sda1"), ("8:17", "/media/usb", "ext4", "/dev/sdb1"),
              ("253:0", "/srv/lvm", "xfs", "/dev/mapper/vg-backup"))
    stat = fake_stat({"/": os.makedev(8, 1), "/media/usb": os.makedev(8, 17), "/srv/lvm": os.makedev(253, 0)})
    assert b.classify(Path("/media/usb/logos"), DATA, text, stat, sys_root) == b.OTHER_DISK
    assert b.classify(Path("/srv/lvm/logos"), DATA, text, stat, sys_root) == b.OTHER_DISK      # LVM on the other disk
    # btrfs (no block device of its own): through its source device.
    text2 = mi(("0:40", "/", "btrfs", "/dev/sda1"), ("0:41", "/media/usb", "btrfs", "/dev/sdb1"))
    stat2 = fake_stat({"/": os.makedev(0, 40), "/media/usb": os.makedev(0, 41)},
                      {"/dev/sda1": os.makedev(8, 1), "/dev/sdb1": os.makedev(8, 17)})
    assert b.classify(Path("/media/usb/logos"), DATA, text2, stat2, sys_root) == b.OTHER_DISK


def test_where_cannot_tell():
    stat = fake_stat({"/": os.makedev(0, 30), "/mnt/x": os.makedev(0, 31)})
    text = mi(("0:30", "/", "overlay", "overlay"), ("0:31", "/mnt/x", "fuse.something", "x"))
    assert b.classify(Path("/mnt/x"), DATA, text, stat) == b.UNKNOWN          # an unknown fuse filesystem
    assert b.classify(Path("/mnt/x"), DATA, "", stat) == b.UNKNOWN              # no mountinfo
    assert b.parse_mountinfo("36 25 0:31 / /mnt/a\\040b rw - nfs4 nas:/x rw")[0]["point"] == "/mnt/a b"


def test_where_has_a_time_limit_and_remembers(monkeypatch):
    monkeypatch.setattr(b, "_WHERE", {})
    gate = threading.Event()
    hung = lambda: gate.wait(5) and b.NETWORK                                    # noqa: E731
    assert b.where(Path("/mnt/dead"), timeout=0.05, now=NOW, probe=hung) == b.UNKNOWN
    # While that probe is stuck, no second one starts: unknown again, at once.
    called = []
    assert b.where(Path("/mnt/dead"), timeout=0.05, now=NOW + 1, probe=lambda: called.append(1) or b.NETWORK) == b.UNKNOWN
    assert not called
    gate.set()
    b._WHERE["busy"].join(1)
    assert b.where(Path("/mnt/dead"), now=NOW + 2, probe=lambda: b.NETWORK) == b.NETWORK
    assert b.where(Path("/mnt/dead"), now=NOW + 3, probe=lambda: b.SAME_DISK) == b.NETWORK        # remembered
    assert b.where(Path("/mnt/dead"), now=NOW + 3 + b.WHERE_KEEP_S, probe=lambda: b.SAME_DISK) == b.SAME_DISK
    assert b.where(Path("/mnt/boom"), now=NOW, probe=lambda: 1 / 0) == b.UNKNOWN                  # a probe that breaks


def test_status_says_where(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "where", lambda folder, data=None: b.SAME_DISK)
    assert b.status(NOW, {"LOGOS_BACKUP_DIR": str(tmp_path)}, systemd())["where"] == b.SAME_DISK


# ── Agents (stage 3): GET /api/v2/backups/agents ────────────────────────────────────────────────

def _manifest(tmp_path, **extra):
    latest = tmp_path / "latest"
    latest.mkdir(parents=True, exist_ok=True)
    files = {n: {"bytes": 10, "sha256": "x"} for n in ("brain-alex.bundle", "agent-alex.tar.gz", "state-alex.db.gz",
                                                        "brain-household.bundle", "kept-removed-dan.tar")}
    m = {"finished": "2027-01-15T08:00:00Z", "agents": ["alex", "household"], "files": files,
         "kept": [{"file": "kept-removed-dan.tar", "person": "dan", "agent": "dan", "why": "removed", "made": NOW - 2 * 86400,
                   "kept_until": NOW + 28 * 86400, "in_backup": True, "bytes": 10}]}
    m.update(extra)
    (latest / "manifest.json").write_text(json.dumps(m))
    return tmp_path


def test_the_manifest_names_its_files_and_kept_copies(tmp_path):
    m = b.read_manifest(_manifest(tmp_path))
    assert "kept-removed-dan.tar" in m["names"] and m["kept"][0]["person"] == "dan"
    assert b.parts_of("alex", m["names"]) == ["brain", "memories", "conversations"]
    # an older manifest, without kept copies
    m = b.read_manifest(_manifest(tmp_path, kept=None))
    assert m["kept"] == []


def _overview(tmp_path, me="pat", may_people=True, import_on=True):
    people = [{"username": "alex", "display_name": "Alex", "agent": "alex"}, {"username": "bo", "display_name": "Bo", "agent": "bo"}]
    removed = [{"username": "dan", "display_name": "Dan", "agent": "dan", "removed_at": NOW - 2 * 86400, "delete_after": NOW + 28 * 86400}]
    exports = {"alex": [{"id": "a" * 16, "created": NOW - 86400, "expires": NOW + 6 * 86400},
                        {"id": "b" * 16, "created": NOW - 3 * 86400, "expires": NOW + 4 * 86400}], "bo": []}
    copies = {"bo": [{"id": "c" * 16, "made": NOW - 3600, "delete_after": NOW + 30 * 86400, "bytes": 5, "why": "import"}]}
    out = b.agents_overview(b.read_manifest(_manifest(tmp_path)), people, removed, exports, copies,
                            {"username": me}, may_people, import_on, NOW)
    return {r["display_name"]: r for r in out["agents"]}


def test_one_row_per_persons_agent_with_what_the_backup_has(tmp_path):
    rows = _overview(tmp_path)
    assert list(rows) == ["Alex", "Bo", "Dan", "household"]           # the removed after, the household's agent last
    alex, bo, dan, house = rows["Alex"], rows["Bo"], rows["Dan"], rows["household"]
    assert alex["parts"] == ["brain", "memories", "conversations"] and alex["kept"] == []
    assert alex["exports"] == {"count": 2, "newest": NOW - 86400, "oldest": NOW - 3 * 86400, "expires": NOW + 4 * 86400}
    assert bo["parts"] == [] and bo["exports"] == {"count": 0}        # made since the last backup
    assert bo["kept"] == [{"why": "import", "made": NOW - 3600, "kept_until": NOW + 30 * 86400, "bytes": 5, "in_backup": False}]
    assert bo["put_back"] == "copies"
    assert dan["removed"] and dan["parts"] == [] and dan["kept"][0]["in_backup"] and dan["put_back"] == "people"
    assert house["username"] is None and house["parts"] == ["brain"] and not house["open"]


def test_who_may_open_what_is_not_widened(tmp_path):
    # Without the people capability: their own row opens, nobody else's, and no Restore
    rows = _overview(tmp_path, me="bo", may_people=False)
    assert rows["Bo"]["open"] and rows["Bo"]["self"] and rows["Bo"]["put_back"] == "copies"
    assert not rows["Alex"]["open"] and rows["Dan"]["put_back"] is None
    # Bringing in switched off: the kept copies are listed, Put back is not offered (its sheet answers no)
    assert _overview(tmp_path, import_on=False)["Bo"]["put_back"] is None


def test_gather_reads_where_logos_keeps_them(tmp_path, monkeypatch):
    from gateway import agent_export as ax
    from gateway import agent_import as ai
    from gateway.people import Graveyard
    people = tmp_path / "people"
    env = {"LOGOS_PEOPLE_DIR": str(people), "LOGOS_BACKUP_DIR": str(_manifest(tmp_path / "bk"))}
    g = Graveyard(env)
    g.write("dan", "meta.json", json.dumps({"username": "dan", "display_name": "Dan", "agent": "dan",
                                            "removed_at": NOW - 2 * 86400, "delete_after": NOW + 28 * 86400}).encode())
    c = ai.copies_folder(env) / "bo" / ("c" * 16)
    c.mkdir(parents=True)
    (c / "meta.json").write_text(json.dumps({"id": "c" * 16, "made": NOW - 3600, "delete_after": NOW + 86400, "complete": True}))
    d = ax.folder(env) / "alex"
    d.mkdir(parents=True)
    (d / f"{'a' * 16}{ax.SUFFIX}").write_bytes(b"x")
    (d / f"{'a' * 16}.json").write_text(json.dumps({"id": "a" * 16, "created": NOW - 86400, "expires": NOW + 86400}))

    class DB:
        def list_users(self, limit=0):
            return [{"username": "alex", "display_name": "Alex", "status": "active"},
                    {"username": "bo", "display_name": "Bo", "status": "active"}], 2

        def get_user_by_username(self, u):
            return {"username": u, "display_name": u.title()}

    class RT:
        def __init__(self):
            self.env = env

    monkeypatch.setattr(ax.Exporter, "agent_of", lambda self, u: u)
    out = b.gather_agents(env, RT(), DB(), {"username": "alex"}, True, True, NOW)
    rows = {r["display_name"]: r for r in out["agents"]}
    assert rows["Alex"]["exports"]["count"] == 1 and rows["Alex"]["parts"] == ["brain", "memories", "conversations"]
    assert rows["Bo"]["kept"][0]["why"] == "import" and rows["Dan"]["removed"] and rows["Dan"]["kept"][0]["in_backup"]
    assert out["export_keep_days"] == ax.KEEP_DAYS and out["kept_days"] == ai.KEEP_DAYS


@pytest.fixture
def agents_app(monkeypatch):
    role = {"role": "admin"}
    monkeypatch.setattr("gateway.dashboard_api._user", lambda request: {"role": role["role"], "username": "x", "id": "1"})
    a = web.Application()
    b.register(a)
    a["role"] = role
    a["backups_agents_factory"] = lambda me, may_people, import_on: {"agents": [], "may_people": may_people}
    return a


def test_the_agents_list_is_for_whoever_manages_logos(agents_app):
    async def run():
        out = []
        async with TestClient(TestServer(agents_app)) as c:
            for role in ("user", "admin"):
                agents_app["role"]["role"] = role
                r = await c.get("/api/v2/backups/agents")
                out.append((r.status, await r.json()))
        return out
    (code, body), (code2, body2) = asyncio.run(run())
    assert code == 403 and body["error"] == "forbidden"
    assert code2 == 200 and body2 == {"agents": [], "may_people": True}


# ── set on the page (16 Dec): the folder, the time of night, the nights kept ─────────────────

def test_settings_are_read_clean_and_the_folder_set_on_the_page_comes_first(tmp_path):
    assert b.read_settings(tmp_path) == {}
    b.settings_path(tmp_path).parent.mkdir()
    b.settings_path(tmp_path).write_text(json.dumps({"folder": "relative", "time": "25:00", "keep": 3, "x": 1}))
    assert b.read_settings(tmp_path) == {}                               # nothing valid: nothing given
    assert b.write_settings({"folder": "/mnt/nas", "time": "03:15", "keep": 7}, tmp_path)["keep"] == 7
    assert b.read_settings(tmp_path) == {"folder": "/mnt/nas", "time": "03:15", "keep": 7}
    assert b.write_settings({"keep": 30}, tmp_path) == {"folder": "/mnt/nas", "time": "03:15", "keep": 30}
    assert str(b.folder({"LOGOS_BACKUP_DIR": "/mnt/x"}, {"folder": "/mnt/nas"})) == "/mnt/nas"
    assert str(b.folder({"LOGOS_BACKUP_DIR": "/mnt/x"})) == "/mnt/x"   # an env given, no settings: the file is not read
    s = b.status(NOW, {"LOGOS_BACKUP_DIR": str(tmp_path)}, lambda argv: "", {"time": "03:15", "keep": 7})
    assert (s["time"], s["keep"], s["keeps"], s["copies"]) == ("03:15", 7, [1, 7, 30], 0)
    s = b.status(NOW, {"LOGOS_BACKUP_DIR": str(tmp_path)}, lambda argv: "")
    assert (s["time"], s["keep"]) == (b.DEFAULT_TIME, 1)


def test_a_folder_is_tried_before_it_is_taken(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "where", lambda *a, **k: b.NETWORK)
    data = tmp_path / ".logos"
    data.mkdir()
    assert "full path" in b.check_folder("", data)["error"]
    assert "full path" in b.check_folder("backups/logos", data)["error"]
    assert "does not exist" in b.check_folder(str(tmp_path / "no" / "such"), data)["error"]
    assert "inside Logos" in b.check_folder(str(data / "backups"), data)["error"]
    assert "whole disk" in b.check_folder("/", data)["error"]
    (tmp_path / "file").write_text("x")
    assert "a file" in b.check_folder(str(tmp_path / "file"), data)["error"]
    good = b.check_folder(str(tmp_path / "share") + "/", data)           # its parent is there: it is made
    assert good == {"folder": str(tmp_path / "share"), "where": b.NETWORK} and (tmp_path / "share").is_dir()
    assert list((tmp_path / "share").iterdir()) == []                    # the file it tried with is gone
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        if not __import__("os").access(locked, __import__("os").W_OK):  # (root may write anywhere)
            assert "not allowed" in b.check_folder(str(locked), data)["error"]
    finally:
        locked.chmod(0o700)


def test_the_time_of_night_is_a_drop_in_on_the_timer(tmp_path):
    ran = []
    assert b.set_time("7:5", tmp_path, lambda argv: ran.append(argv) or 0) == "That is not a time."
    assert b.set_time("03:15", tmp_path, lambda argv: ran.append(argv) or 0) is None
    text = b.timer_dropin(tmp_path).read_text()
    assert "[Timer]\nOnCalendar=\nOnCalendar=*-*-* 03:15:00\n" in text  # the first line clears the timer's own time
    assert ran == [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "restart", b.TIMER]]
    assert "did not take it" in b.set_time("04:00", tmp_path, lambda argv: 1)


def test_copies_counts_latest_and_the_days_kept(tmp_path):
    for name in ("latest", "2026-12-14", "2026-12-13", "notes", ".old-1"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "manifest.json").write_text("{}")
    (tmp_path / "2026-12-12").mkdir()                                    # a day's name, but not one of ours
    assert b.copies(tmp_path) == 3 and b.copies(tmp_path / "nothing") == 0


@pytest.fixture
def set_app(tmp_path, monkeypatch):
    role = {"role": "admin"}
    monkeypatch.setattr("gateway.dashboard_api._user", lambda request: {"role": role["role"], "username": "x", "id": "1"})
    kind = {"where": b.NETWORK}
    monkeypatch.setattr(b, "where", lambda *a, **k: kind["where"])
    a = web.Application()
    b.register(a)
    ran = []
    a["role"], a["backups_home"], a["backups_run"], a["ran"], a["kind"] = role, tmp_path, (lambda argv: ran.append(argv) or 0), ran, kind
    return a


def put(app, steps):
    async def run():
        out = []
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            for role, csrf, body in steps:
                app["role"]["role"] = role
                r = await c.put("/api/v2/backups/settings", json=body, headers={"X-CSRF-Token": "t"} if csrf else {})
                out.append((r.status, await r.json(content_type=None) if r.content_type == "application/json" else None))
        return out
    return asyncio.run(run())


def test_the_settings_are_for_whoever_manages_logos_and_only_what_is_valid_is_saved(set_app, tmp_path):
    share = tmp_path / "share"
    got = put(set_app, [("admin", False, {"keep": 7}), ("user", True, {"keep": 7}), ("admin", True, {"keep": 3}),
                        ("admin", True, {"time": "late"}), ("admin", True, {}), ("admin", True, {"folder": "nas"}),
                        ("admin", True, {"keep": 7, "time": "03:15", "folder": str(share)})])
    assert [g[0] for g in got] == [403, 403, 400, 400, 400, 400, 200]
    assert got[5][1]["error"] == "bad_folder" and "full path" in got[5][1]["message"]
    assert got[6][1]["saved"] == {"folder": str(share), "time": "03:15", "keep": 7} == b.read_settings(tmp_path)
    assert "03:15:00" in b.timer_dropin(tmp_path).read_text() and len(set_app["ran"]) == 2


def test_a_folder_on_logoss_own_disk_is_asked_about_first(set_app, tmp_path):
    set_app["kind"]["where"] = b.SAME_DISK
    here = str(tmp_path / "here")
    got = put(set_app, [("admin", True, {"folder": here}), ("admin", True, {"folder": here, "sure": True})])
    assert got[0][0] == 409 and got[0][1]["error"] == "same_disk" and "loses Logos and its backup together" in got[0][1]["message"]
    assert got[1][0] == 200 and b.read_settings(tmp_path) == {"folder": here}


def test_a_time_the_timer_does_not_take_is_not_saved(set_app, tmp_path):
    set_app["backups_run"] = lambda argv: 1
    (code, body), = put(set_app, [("admin", True, {"time": "03:15", "keep": 7})])
    assert code == 502 and body["error"] == "time_not_set" and b.read_settings(tmp_path) == {}


def test_each_agent_goes_by_its_own_name(tmp_path, monkeypatch):
    """16 Dec: the rows named the people ("Pat"), where the household calls the agents by name ("Quill")."""
    from gateway import agent_export as ax
    people = tmp_path / "people"
    people.mkdir()
    env = {"LOGOS_PEOPLE_DIR": str(people), "LOGOS_BACKUP_DIR": str(_manifest(tmp_path / "bk"))}

    class RT:
        def __init__(self):
            self.env = env

        def load(self, name):
            return {"pat": {"display_name": "Quill"}, "sam": {"display_name": "sam"}}.get(name) or (_ for _ in ()).throw(KeyError(name))

    class DB:
        def list_users(self, limit=0):
            return [{"username": u, "display_name": u.title(), "status": "active"} for u in ("pat", "sam")], 2

        def get_user_by_username(self, u):
            return None

    monkeypatch.setattr(ax.Exporter, "agent_of", lambda self, u: u)
    out = b.gather_agents(env, RT(), DB(), {"username": "pat", "role": "admin"}, True, True)
    names = {r["agent"]: r["agent_name"] for r in out["agents"]}
    assert names["pat"] == "Quill" and names["sam"] is None             # its own name; none of its own: the person's
    assert all(r["agent_name"] is None for r in out["agents"] if r["agent"] not in ("pat", "sam"))   # one that cannot be read
